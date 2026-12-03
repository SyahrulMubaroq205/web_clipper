import hashlib
import logging
import shutil
import time
from contextlib import asynccontextmanager
from pathlib import Path, PurePosixPath
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from .composition import rank_clip, split_panels, uses_camera
from .config import ROOT, Settings
from .database import ACTIVE, Database, encode, enqueue, expire_jobs, fingerprint, get_job, public_job, record, uid
from .media import MEDIA_EXTENSIONS, MediaError, probe, require_space
from .models import MODELS, WHISPER_DECODE_VERSION, model_ready
from .moments import RANKING_VERSIONS
from .projects import (
    analysis, change_source, clip_row, detach_source, ensure_proxy, forget_youtube_source, get_asset,
    insert_clip, need_source, project_row, proxy_file, public_clip, require_current_source, snapshot,
    source_clips, split_asset, touch, validate_clip, youtube_id,
)
from .schema import (
    AnalysisInput, ClipInput, ClipOrder, ClipUpdate, Cue, ProjectInput, RenderInput, RestoreSourceInput,
    TranslationInput, YoutubeSourceInput,
)
from .subtitles import from_segments
from .speakers import MAX_AUTO_MS
from .youtube import queue_youtube


LOG = logging.getLogger(__name__)


def store_upload(db, project_id, role, name, path, byte_count, digest, analysis_input, previous_asset_id):
    settings = db.settings
    info = probe(settings, path)
    expected_format = {".mp4": "mov", ".mov": "mov", ".webm": "webm"}[path.suffix]
    if expected_format not in info["format"].split(","):
        raise HTTPException(422, "Isi video tidak cocok dengan format MP4, MOV, atau WebM yang dipilih.")
    with db.connect(write=True) as conn:
        project = project_row(conn, project_id)
        if role == "source" and previous_asset_id is not None:
            require_current_source(project, previous_asset_id)

        asset = record(conn.execute("SELECT * FROM assets WHERE digest=? ORDER BY rowid LIMIT 1", (digest,)).fetchone(), "info")
        if asset is None:
            asset_id = uid()
            asset = {"id": asset_id, "path": f"sources/{asset_id}{path.suffix}", "name": name, "digest": digest,
                     "bytes": byte_count, "info": info}
            conn.execute("INSERT INTO assets VALUES(?,?,?,?,?,?)",
                         (asset_id, asset["path"], name, digest, byte_count, encode(info)))
        destination = settings.path(asset["path"])
        if not destination.exists():
            path.replace(destination)
        if role == "source":
            change_source(conn, project, asset["id"])
        elif role == "camera":
            conn.execute("UPDATE projects SET camera_id=?,updated=? WHERE id=?", (asset["id"], time.time(), project_id))
        else:
            conn.execute("INSERT OR IGNORE INTO project_split_assets VALUES (?,?)", (project_id, asset["id"]))
            touch(conn, project_id)
        ensure_proxy(conn, project_id, asset, settings)
        job = None
        if role == "source" and (analysis_input or project["youtube_id"]):
            options = analysis_input or AnalysisInput()
            job = enqueue(conn, project_id, "analysis", {"asset": asset, **options.model_dump()})
        return {"project": snapshot(conn, project_row(conn, project_id), settings), "job": public_job(job) if job else None,
                "asset_id": asset["id"]}


def render_payload(conn, project, settings, body, *, preview=False):
    source = need_source(conn, project, settings)
    camera = get_asset(conn, project["camera_id"], settings)
    clips = []
    split_assets = {}
    transcript = None
    for rank, clip_id in enumerate(body.clip_ids, 1):
        clip = ClipInput.model_validate(record(clip_row(conn, project["id"], clip_id), "content")["content"])
        validate_clip(clip, source)
        if body.ranking:
            rank_clip(clip, body.ranking.title, rank)
            if clip.track == "original" and not clip.tracks.get("original"):
                if transcript is None:
                    transcript = analysis(conn, project["id"], source["id"]) or {}
                cues = from_segments(transcript.get("segments", []), clip.start_ms, clip.end_ms, words=True)
                if cues:
                    clip.tracks["original"] = [Cue.model_validate(cue) for cue in cues]
        if not camera and uses_camera(clip, bool(project["camera_id"])):
            status = 409 if project["camera_id"] else 422
            raise HTTPException(status, "File webcam tidak tersedia. Pasangkan kembali atau pilih sumber lain.")
        if clip.composition.mode == "split":
            for panel in split_panels(clip, bool(camera)):
                if panel.source not in {"project", "camera"} and panel.source not in split_assets:
                    asset = split_asset(conn, project["id"], panel.source, settings)
                    if asset is None:
                        raise HTTPException(409, "Video area Split tidak tersedia di proyek ini. Pilih sumber lain.")
                    split_assets[panel.source] = asset
        clips.append(clip.model_dump())
    first_aspect = clips[0]["composition"]["aspect_ratio"]
    aspect_ratio = first_aspect if preview or body.ranking else body.aspect_ratio or first_aspect
    return {"source": source, "camera": camera, "split_assets": split_assets, "clips": clips, "resolution": body.resolution, "aspect_ratio": aspect_ratio,
            "burn": body.burn, "srt": body.srt and not preview, "title": project["title"]}


def create_app(settings=None):
    settings = settings or Settings.load()
    db = Database(settings)
    hosts = {urlsplit(origin).netloc.lower() for origin in settings.origins}
    dist = ROOT / "frontend" / "dist"

    @asynccontextmanager
    async def lifespan(_app):
        await run_in_threadpool(db.migrate)
        yield

    app = FastAPI(title="Clipper", version="1.0.0", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def protect(request: Request, call_next):
        host = request.headers.get("host", "").lower()
        origin = request.headers.get("origin")
        unsafe = request.method not in {"GET", "HEAD", "OPTIONS"}
        if host not in hosts:
            return JSONResponse({"detail": "Host tidak terdaftar untuk Clipper."}, status_code=400)
        if (origin and origin not in settings.origins) or (unsafe and request.headers.get("sec-fetch-site") == "cross-site"):
            return JSONResponse({"detail": "Origin tidak diizinkan."}, status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = "frame-ancestors 'none'; object-src 'none'; base-uri 'none'"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(MediaError)
    async def handle_media(_request, error):
        return JSONResponse({"detail": str(error)}, status_code=422)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request, error):
        item = error.errors()[0]
        message = item["msg"].removeprefix("Value error, ")
        if not item["type"].startswith("value_error"):
            message = f"Nilai untuk {item['loc'][-1]} tidak valid. Periksa kembali pengaturan."
        return JSONResponse({"detail": message}, status_code=422)

    @app.get("/api/health")
    def health():
        return {"status": "ok", "models": {key: model_ready(settings, key) for key in MODELS}}

    @app.get("/api/storage")
    def storage():
        usage = shutil.disk_usage(settings.data)
        sizes = {}
        for name in ("sources", "previews", "exports", "tmp", "models"):
            directory = settings.models if name == "models" else settings.path(name)
            sizes[name] = sum(stat.st_size for stat in (_stat(path) for path in directory.rglob("*")) if stat)
        return {"free": usage.free, "total": usage.total, "used": sum(sizes.values()), "categories": sizes}

    @app.delete("/api/storage/cache")
    def clean_cache():
        removed = 0
        with db.connect(write=True) as conn:
            if conn.execute("SELECT 1 FROM jobs WHERE status='running'").fetchone():
                raise HTTPException(409, "Tunggu proses yang berjalan selesai sebelum membersihkan cache.")
            files = conn.execute("SELECT f.* FROM files f JOIN jobs j ON f.job_id=j.id WHERE j.kind='preview'").fetchall()
            for entry in files:
                try:
                    settings.path(entry["path"]).unlink(missing_ok=True)
                except OSError:
                    continue
                conn.execute("DELETE FROM files WHERE id=?", (entry["id"],))
                conn.execute("UPDATE jobs SET result=NULL WHERE id=?", (entry["job_id"],))
                removed += 1
        return {"removed": removed}

    @app.get("/api/projects")
    def list_projects():
        with db.connect() as conn:
            rows = conn.execute("SELECT id,title,youtube_id,created,updated FROM projects ORDER BY updated DESC")
            return [dict(row) for row in rows]

    @app.post("/api/projects", status_code=201)
    def create_project(data: ProjectInput):
        reference = youtube_id(data.youtube_url)
        title = data.title.strip()
        if not title:
            raise HTTPException(422, "Isi judul proyek.")
        project_id, now = uid(), time.time()
        with db.connect(write=True) as conn:
            paired = conn.execute("SELECT asset_id FROM youtube_sources WHERE youtube_id=?", (reference,)).fetchone()
            asset = get_asset(conn, paired["asset_id"], settings) if paired else None
            conn.execute("INSERT INTO projects(id,title,youtube_id,source_id,created,updated) VALUES(?,?,?,?,?,?)",
                         (project_id, title, reference, asset["id"] if asset else None, now, now))
            if asset:
                ensure_proxy(conn, project_id, asset, settings)
            if data.remote:
                enqueue(conn, project_id, "remote", data.remote.model_dump())
            return snapshot(conn, project_row(conn, project_id), settings)

    @app.get("/api/projects/{project_id}")
    def open_project(project_id: str):
        with db.connect() as conn:
            return snapshot(conn, project_row(conn, project_id), settings)

    @app.put("/api/projects/{project_id}/youtube-source")
    def set_youtube_source(project_id: str, options: YoutubeSourceInput):
        with db.connect(write=True) as conn:
            project = project_row(conn, project_id)
            source = need_source(conn, project, settings)
            if not project["youtube_id"] or source["id"] != options.asset_id:
                raise HTTPException(409, "Pasangan sumber berubah. Muat ulang proyek dan coba lagi.")
            if options.reuse:
                conn.execute("INSERT INTO youtube_sources VALUES(?,?) ON CONFLICT(youtube_id) DO UPDATE SET asset_id=excluded.asset_id",
                             (project["youtube_id"], source["id"]))
            else:
                forget_youtube_source(conn, project)
            return snapshot(conn, project, settings)

    @app.delete("/api/projects/{project_id}/media/source")
    def remove_source(project_id: str, asset_id: str = Query(min_length=1, max_length=64)):
        with db.connect(write=True) as conn:
            detach_source(conn, project_row(conn, project_id), asset_id)
            return snapshot(conn, project_row(conn, project_id), settings)

    @app.put("/api/projects/{project_id}/media/source/restore")
    def restore_source(project_id: str, options: RestoreSourceInput):
        with db.connect(write=True) as conn:
            project = project_row(conn, project_id)
            active = get_asset(conn, project["source_id"], settings)
            if (active["id"] if active else None) != options.previous_asset_id:
                raise HTTPException(409, "File sumber sudah berubah. Muat ulang proyek dan coba lagi.")
            known = conn.execute("SELECT 1 FROM clips WHERE project_id=? AND asset_id=?", (project_id, options.asset_id)).fetchone()
            source = get_asset(conn, options.asset_id, settings) if known else None
            if source is None:
                raise HTTPException(404, "File sebelumnya tidak tersedia di proyek ini.")
            change_source(conn, project, source["id"])
            ensure_proxy(conn, project_id, source, settings)
            return snapshot(conn, project_row(conn, project_id), settings)

    @app.put("/api/projects/{project_id}/media/{role}")
    async def upload(project_id: str, role: Literal["source", "camera", "split"], request: Request,
                     filename: str = Query(min_length=1, max_length=240), analyze: bool = False,
                     previous_asset_id: str | None = Query(default=None, min_length=1, max_length=64),
                     model: Literal["base", "small"] = "base", language: Literal["id", "en", "auto"] = "auto"):
        with db.connect() as conn:
            project_row(conn, project_id)
        name = PurePosixPath(filename.replace("\\", "/")).name
        suffix = Path(name).suffix.lower()
        if suffix not in MEDIA_EXTENSIONS:
            raise HTTPException(415, "Pilih video MP4, MOV, atau WebM.")
        try:
            expected = int(request.headers.get("content-length", 0))
        except ValueError as error:
            raise HTTPException(400, "Ukuran unggahan tidak valid.") from error
        if expected < 0:
            raise HTTPException(400, "Ukuran unggahan tidak valid.")
        if expected > settings.upload_limit:
            raise HTTPException(413, "File melampaui batas ukuran unggahan.")
        require_space(settings.data, expected)
        path = settings.path(f"tmp/upload-{uid()}{suffix}")
        count, digest = 0, hashlib.sha256()
        options = AnalysisInput(model=model, language=language) if analyze else None
        try:
            with path.open("xb") as output:
                async for chunk in request.stream():
                    count += len(chunk)
                    if count > settings.upload_limit:
                        raise HTTPException(413, "File melampaui batas ukuran unggahan.")
                    if chunk:
                        require_space(settings.data, len(chunk))
                        await run_in_threadpool(output.write, chunk)
                        digest.update(chunk)
            if not count:
                raise HTTPException(422, "File kosong.")
            return await run_in_threadpool(store_upload, db, project_id, role, name, path, count, digest.hexdigest(), options, previous_asset_id)
        except ClientDisconnect as error:
            raise HTTPException(400, "Unggahan terputus. Pilih file dan coba lagi.") from error
        except OSError as error:
            LOG.exception("Upload failed")
            raise HTTPException(507, "Video tidak dapat disimpan. Periksa ruang disk dan izin penyimpanan.") from error
        finally:
            path.unlink(missing_ok=True)

    @app.post("/api/projects/{project_id}/analysis", status_code=202)
    def start_analysis(project_id: str, options: AnalysisInput):
        with db.connect(write=True) as conn:
            project = project_row(conn, project_id)
            asset = get_asset(conn, project["source_id"], settings)
            if asset is None:
                return public_job(queue_youtube(conn, project, "analysis", options.model_dump()))
            return public_job(enqueue(conn, project_id, "analysis", {"asset": asset, **options.model_dump()}))

    def start_ranking(project_id: str, options: AnalysisInput, mode: str):
        with db.connect(write=True) as conn:
            project = project_row(conn, project_id)
            asset = get_asset(conn, project["source_id"], settings)
            if asset is None:
                if project["youtube_id"] and not model_ready(settings, "laughter"):
                    raise HTTPException(409, "Pasang model tawa dengan .\\setup.ps1 -ModelsOnly -Models laughter.")
                return public_job(queue_youtube(conn, project, mode, options.model_dump()))
            if asset["info"]["audio_stream"] is None:
                raise HTTPException(422, "Video sumber membutuhkan audio untuk mencari reaksi tawa.")
            payload = {"asset": asset, "title": project["title"], "algorithm": RANKING_VERSIONS[mode], **options.model_dump()}
            previous = conn.execute(
                "SELECT j.id,f.path FROM jobs j JOIN files f ON f.job_id=j.id AND f.kind='mp4' "
                "WHERE j.project_id=? AND j.kind=? AND j.fingerprint=? AND j.status='succeeded' "
                "ORDER BY j.updated DESC LIMIT 1",
                (project_id, mode, fingerprint(payload)),
            ).fetchone()
            if previous and settings.path(previous["path"]).is_file():
                return public_job(get_job(conn, previous["id"]))
            if not model_ready(settings, "laughter"):
                raise HTTPException(409, "Pasang model tawa dengan .\\setup.ps1 -ModelsOnly -Models laughter.")
            return public_job(enqueue(conn, project_id, mode, payload))

    @app.post("/api/projects/{project_id}/funny", status_code=202)
    def start_funny(project_id: str, options: AnalysisInput):
        return start_ranking(project_id, options, "funny")

    @app.post("/api/projects/{project_id}/random", status_code=202)
    def start_random(project_id: str, options: AnalysisInput):
        return start_ranking(project_id, options, "random")

    @app.post("/api/projects/{project_id}/clips", status_code=201)
    def create_clip(project_id: str, clip: ClipInput):
        with db.connect(write=True) as conn:
            project = project_row(conn, project_id)
            source = need_source(conn, project, settings)
            conn.execute("UPDATE projects SET source_id=? WHERE id=?", (source["id"], project_id))
            return insert_clip(conn, project, clip, source)

    @app.put("/api/projects/{project_id}/clip-order")
    def order_clips(project_id: str, body: ClipOrder):
        with db.connect(write=True) as conn:
            project = project_row(conn, project_id)
            ids = {row["id"] for row in source_clips(conn, project)}
            if set(body.clip_ids) != ids or len(body.clip_ids) != len(ids):
                raise HTTPException(409, "Daftar klip berubah. Muat ulang proyek dan coba lagi.")
            conn.executemany("UPDATE clips SET position=? WHERE id=?", enumerate(body.clip_ids))
            touch(conn, project_id)
        return {"clip_ids": body.clip_ids}

    @app.put("/api/projects/{project_id}/clips/{clip_id}")
    def edit_clip(project_id: str, clip_id: str, body: ClipUpdate):
        with db.connect(write=True) as conn:
            project = project_row(conn, project_id)
            source = need_source(conn, project, settings)
            row = clip_row(conn, project_id, clip_id)
            if row["revision"] != body.revision:
                raise HTTPException(409, "Klip berubah di perangkat lain. Buka kembali klip sebelum menyimpan.")
            validate_clip(body, source)
            conn.execute("UPDATE clips SET revision=revision+1,content=? WHERE id=?", (encode(body.model_dump(exclude={"revision"})), clip_id))
            touch(conn, project_id)
            return public_clip(clip_row(conn, project_id, clip_id))

    @app.delete("/api/projects/{project_id}/clips/{clip_id}")
    def delete_clip(project_id: str, clip_id: str):
        with db.connect(write=True) as conn:
            clip_row(conn, project_id, clip_id)
            conn.execute("DELETE FROM clips WHERE id=?", (clip_id,))
            touch(conn, project_id)
        return {"deleted": clip_id}

    @app.get("/api/projects/{project_id}/clips/{clip_id}/auto-captions")
    def auto_captions(project_id: str, clip_id: str):
        with db.connect() as conn:
            project = project_row(conn, project_id)
            source = need_source(conn, project, settings)
            clip = public_clip(clip_row(conn, project_id, clip_id))
            result = analysis(conn, project_id, source["id"])
            return from_segments(result["segments"], clip["start_ms"], clip["end_ms"]) if result else []

    @app.post("/api/projects/{project_id}/clips/{clip_id}/auto-captions", status_code=202)
    def transcribe_clip(project_id: str, clip_id: str, options: AnalysisInput):
        with db.connect(write=True) as conn:
            project = project_row(conn, project_id)
            source = need_source(conn, project, settings)
            clip = public_clip(clip_row(conn, project_id, clip_id))
            if source["info"]["audio_stream"] is None:
                raise HTTPException(422, "Video sumber tidak memiliki audio untuk ditranskripsi.")
            payload = {
                "asset": source, "clip_id": clip_id, "start_ms": clip["start_ms"], "end_ms": clip["end_ms"],
                "words": bool(clip.get("ranking")), "decode_version": WHISPER_DECODE_VERSION[options.model],
                "revision": MODELS[options.model][1],
                **options.model_dump(),
            }
            previous = conn.execute(
                "SELECT id FROM jobs WHERE project_id=? AND kind='caption' AND fingerprint=? AND status='succeeded' ORDER BY updated DESC LIMIT 1",
                (project_id, fingerprint(payload)),
            ).fetchone()
            if previous:
                return public_job(get_job(conn, previous["id"]))
            if not model_ready(settings, options.model):
                raise HTTPException(409, f"Pasang model caption dengan .\\setup.ps1 -ModelsOnly -Models {options.model}.")
            return public_job(enqueue(conn, project_id, "caption", payload))

    @app.get("/api/projects/{project_id}/auto-captions")
    def short_captions(project_id: str, start_ms: int = Query(ge=0), end_ms: int = Query(gt=0),
                       mode: Literal["short", "words"] = "short"):
        with db.connect() as conn:
            source = need_source(conn, project_row(conn, project_id), settings)
            if not start_ms < end_ms <= source["info"]["duration_ms"]:
                raise HTTPException(422, "Pilih rentang yang berada di dalam video sumber.")
            result = analysis(conn, project_id, source["id"])
            return from_segments(result["segments"], start_ms, end_ms, compact=True, words=mode == "words") if result else []

    @app.post("/api/projects/{project_id}/clips/{clip_id}/speakers", status_code=202)
    def start_speaker_detection(project_id: str, clip_id: str, follow_person: int | None = Query(default=None, ge=0, le=5)):
        with db.connect(write=True) as conn:
            source = need_source(conn, project_row(conn, project_id), settings)
            clip = public_clip(clip_row(conn, project_id, clip_id))
            speaker = clip.get("speaker")
            if not speaker or not speaker["enabled"]:
                raise HTTPException(422, "Aktifkan sorotan pembicara di tab Template.")
            if follow_person is None and len(speaker["people"]) < 2:
                raise HTTPException(422, "Tandai minimal dua pembicara di pratinjau.")
            if clip["end_ms"] - clip["start_ms"] > MAX_AUTO_MS:
                raise HTTPException(422, "Pilih klip sampai 3 menit untuk analisis pembicara.")
            if follow_person is not None:
                if follow_person >= len(speaker["people"]):
                    raise HTTPException(422, "Tandai orang yang mau diikuti.")
                person = speaker["people"][follow_person]
                reference = person.get("frame_ms")
                marks = [item["at_ms"] for item in person.get("adjustments", [])]
                marks.append(clip["start_ms"] if reference is None else reference)
                if not any(clip["start_ms"] <= at < clip["end_ms"] for at in marks):
                    raise HTTPException(422, "Tandai posisi wajah pada frame di dalam klip.")
                return public_job(enqueue(conn, project_id, "speaker", {
                    "asset": source, "clip": clip, "speech": [], "follow_person": follow_person,
                }))
            if source["info"]["audio_stream"] is None:
                raise HTTPException(422, "Deteksi pembicara memerlukan audio dari video sumber.")
            result = analysis(conn, project_id, source["id"])
            spans = None if result is None else [
                (cue["start_ms"], cue["end_ms"])
                for cue in from_segments(result["segments"], clip["start_ms"], clip["end_ms"], compact=True)
            ]
            return public_job(enqueue(conn, project_id, "speaker", {"asset": source, "clip": clip, "speech": spans}))

    @app.post("/api/projects/{project_id}/clips/{clip_id}/translation", status_code=202)
    def translate_clip(project_id: str, clip_id: str, body: TranslationInput):
        with db.connect(write=True) as conn:
            clip = public_clip(clip_row(conn, project_id, clip_id))
            if not clip["tracks"].get("original"):
                raise HTTPException(422, "Tambahkan caption asli sebelum menerjemahkan.")
            if clip["tracks"].get(body.target) and not body.replace:
                raise HTTPException(409, "Track terjemahan sudah ada. Pilih ganti track untuk menerjemahkan ulang.")
            return public_job(enqueue(conn, project_id, "translation", {"clip_id": clip_id, "revision": clip["revision"],
                "source": body.source, "target": body.target, "cues": clip["tracks"]["original"]}))

    @app.post("/api/projects/{project_id}/renders/{kind}", status_code=202)
    def start_render(project_id: str, kind: Literal["preview", "export"], body: RenderInput):
        with db.connect(write=True) as conn:
            project = project_row(conn, project_id)
            payload = render_payload(conn, project, settings, body, preview=kind == "preview")
            if kind == "preview":
                if len(body.clip_ids) != 1:
                    raise HTTPException(422, "Pilih satu klip untuk preview.")
                payload["resolution"] = 720
                cached = conn.execute(
                    "SELECT j.id FROM jobs j JOIN files f ON f.job_id=j.id WHERE j.project_id=? AND j.kind='preview' "
                    "AND j.fingerprint=? AND j.status='succeeded' AND f.kind='mp4' ORDER BY j.updated DESC LIMIT 1",
                    (project_id, fingerprint(payload)),
                ).fetchone()
                if cached:
                    job = get_job(conn, cached["id"])
                    file_id = job["result"]["files"]["mp4"]["id"]
                    location = conn.execute("SELECT path FROM files WHERE id=?", (file_id,)).fetchone()
                    if location and settings.path(location["path"]).is_file():
                        return public_job(job)
            return public_job(enqueue(conn, project_id, kind, payload))

    @app.get("/api/projects/{project_id}/jobs")
    def list_jobs(project_id: str):
        with db.connect(write=True) as conn:
            project_row(conn, project_id)
            expire_jobs(conn)
            rows = conn.execute("SELECT * FROM jobs WHERE project_id=? ORDER BY created DESC LIMIT 100", (project_id,))
            return [public_job(record(row, "payload", "result")) for row in rows]

    @app.get("/api/jobs/{job_id}")
    def job_status(job_id: str):
        with db.connect(write=True) as conn:
            expire_jobs(conn)
            job = get_job(conn, job_id)
            if not job:
                raise HTTPException(404, "Pekerjaan tidak ditemukan.")
            return public_job(job)

    @app.post("/api/jobs/{job_id}/{operation}", status_code=202)
    def change_job(job_id: str, operation: Literal["cancel", "retry"]):
        with db.connect(write=True) as conn:
            expire_jobs(conn)
            job = get_job(conn, job_id)
            if not job:
                raise HTTPException(404, "Pekerjaan tidak ditemukan.")
            if operation == "retry":
                if job["status"] not in {"failed", "cancelled"}:
                    raise HTTPException(409, "Hanya pekerjaan gagal atau dibatalkan yang dapat dicoba ulang.")
                if job["kind"] in RANKING_VERSIONS:
                    payload = job["payload"]
                    require_current_source(project_row(conn, job["project_id"]), payload["asset"]["id"])
                    return public_job(enqueue(conn, job["project_id"], job["kind"],
                                              {**payload, "algorithm": RANKING_VERSIONS[job["kind"]]}, retry_of=job_id))
                if job["kind"] == "caption":
                    payload = job["payload"]
                    clip = public_clip(clip_row(conn, job["project_id"], payload["clip_id"]))
                    if any(clip[key] != payload[key] for key in ("start_ms", "end_ms")):
                        raise HTTPException(409, "Rentang klip berubah. Jalankan transkripsi baru dari tab Caption.")
                if job["kind"] == "youtube":
                    project = project_row(conn, job["project_id"])
                    payload = job["payload"]
                    if project["youtube_id"] != payload["video_id"] or get_asset(conn, project["source_id"], settings):
                        raise HTTPException(409, "Sumber proyek sudah berubah. Buka proyek lalu klik proses lagi.")
                    return public_job(queue_youtube(conn, project, payload["operation"], payload["options"], retry_of=job_id))
                return public_job(enqueue(conn, job["project_id"], job["kind"], job["payload"], retry_of=job_id))
            if job["status"] in ACTIVE:
                status = "cancelled" if job["status"] == "queued" else "running"
                stage = "Dibatalkan" if status == "cancelled" else "Membatalkan pekerjaan"
                conn.execute("UPDATE jobs SET cancel_requested=1,status=?,stage=?,updated=? WHERE id=?",
                             (status, stage, time.time(), job_id))
            return public_job(get_job(conn, job_id))

    @app.get("/api/jobs/{job_id}/captions")
    def clip_caption_result(job_id: str):
        with db.connect() as conn:
            job = get_job(conn, job_id)
            if not job or job["kind"] != "caption" or job["status"] != "succeeded":
                raise HTTPException(404, "Hasil caption belum tersedia.")
            payload = job["payload"]
            clip = public_clip(clip_row(conn, job["project_id"], payload["clip_id"]))
            if any(clip[key] != payload[key] for key in ("start_ms", "end_ms")):
                raise HTTPException(409, "Rentang klip berubah. Jalankan transkripsi baru dari tab Caption.")
            return job["result"]["cues"]

    @app.api_route("/api/media/{asset_id}", methods=["GET", "HEAD"])
    def serve_media(asset_id: str):
        with db.connect() as conn:
            asset = get_asset(conn, asset_id, settings)
            if not asset:
                raise HTTPException(404, "File sumber tidak ditemukan.")
            if asset["info"]["browser_ready"]:
                return FileResponse(settings.path(asset["path"]), media_type="video/mp4")
            result = proxy_file(conn, asset_id, settings)
            if result:
                return FileResponse(settings.path(result["path"]), media_type="video/mp4")
        raise HTTPException(409, "Proxy video belum siap.")

    @app.api_route("/api/files/{file_id}", methods=["GET", "HEAD"])
    def serve_result(file_id: str, download: bool = False):
        with db.connect() as conn:
            entry = conn.execute("SELECT f.* FROM files f JOIN jobs j ON f.job_id=j.id WHERE f.id=? AND j.status='succeeded'", (file_id,)).fetchone()
        if not entry or not (path := settings.path(entry["path"])).is_file():
            raise HTTPException(404, "File hasil tidak ditemukan.")
        return FileResponse(path, media_type="video/mp4" if entry["kind"] == "mp4" else "text/plain; charset=utf-8",
                            filename=entry["name"] if download else None)

    if (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    def homepage():
        index = dist / "index.html"
        if not index.is_file():
            raise HTTPException(503, "Build editor belum tersedia. Jalankan .\\setup.ps1 pada laptop host.")
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    return app


def _stat(path):
    try:
        return path.stat() if path.is_file() else None
    except OSError:
        return None


app = create_app()
