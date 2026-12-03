import errno
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from contextlib import contextmanager
from importlib.util import find_spec

from .composition import rank_clip
from .config import ROOT, Settings
from .database import Database, claim, encode, expire_jobs, get_job, uid
from .highlights import suggest
from .laughter import SCAN_VERSION
from .media import MediaError, ffmpeg_base, media_input, proxy, render, require_space, seconds
from .models import MODELS, WHISPER_DECODE_VERSION, require_model
from .moments import RANKING_VERSIONS, select_moments
from .projects import insert_clip
from .remote import prepare_remote_clip
from .schema import ClipInput, Cue, SpeakerStyle
from .speakers import prepare_speaker_samples
from .subtitles import from_segments
from .youtube import prepare_youtube


LOG = logging.getLogger("clipper.worker")


class Cancelled(Exception):
    pass


class Interrupted(Exception):
    pass


class WorkerInUse(Exception):
    pass


@contextmanager
def worker_lock(path):
    with path.open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            if error.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise WorkerInUse from error
            raise
        yield


def supervisor_stop_check():
    # Inspect the control pipe without a blocking read during interpreter shutdown.
    fd = sys.stdin.fileno()
    if os.name != "nt":
        from select import select

        return lambda: bool(select([fd], [], [], 0)[0])

    import ctypes
    import msvcrt
    from ctypes import wintypes

    pipe = wintypes.HANDLE(msvcrt.get_osfhandle(fd))
    peek = ctypes.WinDLL("kernel32", use_last_error=True).PeekNamedPipe
    peek.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD,
                     wintypes.LPDWORD, wintypes.LPDWORD, wintypes.LPDWORD]
    peek.restype = wintypes.BOOL
    available = wintypes.DWORD()

    def stop_requested():
        if peek(pipe, None, 0, None, ctypes.byref(available), None):
            return available.value > 0
        error = ctypes.get_last_error()
        if error in (109, 232, 233):  # Broken or disconnected pipe.
            return True
        raise ctypes.WinError(error)

    return stop_requested


class JobContext:
    def __init__(self, db, job, stopping):
        self.db = db
        self.job = job
        self.stopping = stopping
        self.next_check = 0.0
        self.progress_range = (0, 1)

    def scaled_progress(self, value):
        first, last = self.progress_range
        return first + (last - first) * value

    def check(self, *, force=False):
        if self.stopping():
            raise Interrupted("Worker berhenti. Jalankan aplikasi lalu coba lagi.")
        if not force and time.monotonic() < self.next_check:
            return
        with self.db.connect(write=True) as conn:
            row = conn.execute("SELECT status,cancel_requested FROM jobs WHERE id=?", (self.job["id"],)).fetchone()
            if not row or row["cancel_requested"] or row["status"] != "running":
                raise Cancelled
            conn.execute("UPDATE jobs SET heartbeat=? WHERE id=?", (time.time(), self.job["id"]))
        self.next_check = time.monotonic() + 0.65

    def stage(self, message, progress=None):
        self.check(force=True)
        with self.db.connect(write=True) as conn:
            conn.execute("UPDATE jobs SET stage=?,progress=?,updated=? WHERE id=? AND cancel_requested=0",
                         (message, self.scaled_progress(progress) if progress is not None else None, time.time(), self.job["id"]))

    def run(self, command, folder, *, expected=None, progress=False, cwd=None, failure_message=None, poll=None):
        self.check(force=True)
        progress_path = folder / "progress.log"
        log_path = folder / "process.log"
        if progress:
            command = [command[0], "-nostats", "-progress", "pipe:1", *command[1:]]
        try:
            with progress_path.open("wb") as stdout, log_path.open("wb") as stderr:
                with subprocess.Popen(command, cwd=cwd or folder, stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr,
                                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
                    try:
                        last = 0.0
                        while process.poll() is None:
                            self.check()
                            if (expected or poll) and time.monotonic() - last >= 1:
                                if expected:
                                    self._update_duration(progress_path, expected)
                                if poll:
                                    poll()
                                last = time.monotonic()
                            time.sleep(0.18)
                    except BaseException:
                        process.terminate()
                        try:
                            process.wait(timeout=3)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait()
                        raise
            if process.returncode:
                with log_path.open("rb") as log:
                    log.seek(max(0, log_path.stat().st_size - 2400))
                    details = log.read().decode(errors="replace")
                    LOG.error("Job %s, subprocess exit %s\n%s", self.job["id"], process.returncode, details)
                if (process.returncode & 0xffffffff) == 0xc0000017 or re.search(
                    r"MemoryError|out of memory|(?:cannot|failed to) allocate memory|not enough memory|bad_alloc", details, re.I
                ):
                    raise MediaError("Memori laptop tidak cukup. Tutup aplikasi yang berat lalu coba lagi.")
                raise MediaError(failure_message or "Proses media gagal. Periksa file sumber atau log worker, lalu coba lagi.")
        except FileNotFoundError as error:
            raise MediaError("Program pemroses belum terpasang. Jalankan setup lalu coba lagi.") from error

    def _update_duration(self, path, expected):
        with path.open("rb") as output:
            output.seek(max(0, path.stat().st_size - 4096))
            times = re.findall(rb"out_time_us=(\d+)", output.read())
        if times and expected:
            value = self.scaled_progress(min(0.98, int(times[-1]) / (expected * 1_000_000)))
            with self.db.connect(write=True) as conn:
                conn.execute("UPDATE jobs SET progress=?,updated=? WHERE id=? AND cancel_requested=0 AND COALESCE(progress,-1)<?",
                             (value, time.time(), self.job["id"], value))

    def inference(self, operation, values, folder):
        input_path, output_path = folder / "input.json", folder / "output.json"
        input_path.write_text(encode(values), encoding="utf-8")
        command = [sys.executable, "-m", "backend.inference", operation, str(input_path), str(output_path)]
        if operation in {"transcribe", "laughter"}:
            failure = "Transkripsi Whisper gagal." if operation == "transcribe" else "Analisis tawa gagal."
            self.run(command, folder, cwd=ROOT, expected=values["asset"]["info"]["duration_ms"] / 1000,
                     failure_message=f"{failure} Periksa log worker lalu coba lagi.")
        else:
            self.run(command, folder, cwd=ROOT)
        return json.loads(output_path.read_text(encoding="utf-8"))


def transcribe_asset(db, context, payload, folder):
    asset = payload["asset"]
    if not db.settings.path(asset["path"]).is_file():
        raise MediaError("File sumber hilang. Pasangkan kembali file video.")
    model = payload["model"]
    options = encode({"algorithm": WHISPER_DECODE_VERSION[model], "model": model,
                      "revision": MODELS[model][1], "language": payload["language"]})
    with db.connect() as conn:
        existing = conn.execute("SELECT language,segments FROM transcripts WHERE asset_id=? AND settings=?", (asset["id"], options)).fetchone()
    if existing:
        context.stage("Membaca transkrip tersimpan")
        language, segments = existing["language"], json.loads(existing["segments"])
    elif asset["info"]["audio_stream"] is None:
        language, segments = None, []
    else:
        require_model(db.settings, model)
        context.stage(f"Mentranskripsi dengan Whisper {model}", 0)
        values = context.inference("transcribe", payload, folder)
        language, segments = values["language"], values["segments"]

    return options, language, segments, bool(existing)


def analyze(db, context, job, folder):
    payload = job["payload"]
    asset = payload["asset"]
    options, language, segments, reused = transcribe_asset(db, context, payload, folder)
    context.stage("Menilai momen dari transkrip")
    candidates = suggest(segments, asset["info"]["duration_ms"])
    if asset["info"]["audio_stream"] is None:
        message = "Video ini tidak memiliki trek audio. Tambahkan klip dan caption secara manual."
    elif not segments:
        message = "Ucapan tidak terdeteksi. Tambahkan potongan atau caption secara manual."
    elif not candidates:
        message = "Transkrip siap. Buat klip manual untuk bagian yang ingin dipotong."
    else:
        message = f"{len(candidates)} momen siap ditinjau."

    def save(conn):
        conn.execute("INSERT OR IGNORE INTO transcripts VALUES(?,?,?,?)", (asset["id"], options, language, encode(segments)))
        conn.execute("INSERT INTO analyses VALUES(?,?,?,?,?,?) ON CONFLICT(project_id,asset_id) DO UPDATE SET "
                     "settings=excluded.settings,language=excluded.language,"
                     "message=excluded.message,candidates=excluded.candidates",
                     (job["project_id"], asset["id"], options, language, message, encode(candidates)))
        return {"message": message, "language": language, "candidates": len(candidates), "reused": reused}

    return save


def transcribe_clip(db, context, job, folder):
    payload = job["payload"]
    settings, asset = db.settings, payload["asset"]
    source = settings.path(asset["path"])
    if not source.is_file():
        raise MediaError("File sumber hilang. Pasangkan kembali file video.")
    model = payload["model"]
    require_model(settings, model)
    start, end = payload["start_ms"], payload["end_ms"]
    audio_start = max(0, start - 1600)
    audio_end = min(asset["info"]["duration_ms"], end + 1600)
    duration = audio_end - audio_start
    require_space(settings.data, duration * 32)
    path = folder / "caption.wav"
    context.stage("Mengambil audio sumber di rentang klip", 0)
    command = ffmpeg_base(settings) + media_input(settings, source, audio_start) + [
        "-t", seconds(duration), "-map", f"0:{asset['info']['audio_stream']}", "-vn",
        "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", "-rf64", "auto", path.name,
    ]
    context.run(command, folder)
    audio = {"path": path.relative_to(settings.data).as_posix(), "info": {"duration_ms": duration}}
    context.stage(f"Membaca ulang ucapan dengan Whisper {model}", 0)
    result = context.inference("transcribe", {"asset": audio, "model": model, "language": payload["language"]}, folder)
    cues = from_segments(result["segments"], start - audio_start, end - audio_start, compact=True, words=payload["words"])
    for cue in cues:
        cue["start_ms"] += audio_start
        cue["end_ms"] += audio_start
    message = "Caption baru siap dipakai." if cues else "Ucapan yang jelas belum terbaca pada klip ini."
    return lambda _: {"message": message, "cue_count": len(cues), "cues": cues}


def translate(db, context, job, folder):
    payload = job["payload"]
    target = payload["target"]
    model_key = f"{payload['source']}-{target}"
    require_model(db.settings, model_key)
    if find_spec("torch") is None:
        raise MediaError(f"PyTorch CPU belum tersedia. Jalankan .\\setup.ps1 -ModelsOnly -Models {model_key}.")
    context.stage("Menerjemahkan caption di laptop")
    captions = context.inference("translate", payload, folder)

    def save(conn):
        row = conn.execute("SELECT revision,content FROM clips WHERE id=? AND project_id=?", (payload["clip_id"], job["project_id"])).fetchone()
        if not row or row["revision"] != payload["revision"]:
            raise MediaError("Klip berubah selama penerjemahan. Simpan edit lalu mulai terjemahan baru.")
        content = json.loads(row["content"])
        content["tracks"][target] = captions
        conn.execute("UPDATE clips SET content=?,revision=revision+1 WHERE id=?", (encode(content), payload["clip_id"]))
        return {"message": "Track terjemahan siap.", "clip_id": payload["clip_id"], "track": target}

    return save


def speaker_detection(db, context, job, folder):
    payload = job["payload"]
    clip = payload["clip"]
    person = payload.get("follow_person")
    samples = prepare_speaker_samples(db.settings, context, folder, payload["asset"], clip, payload["speech"])
    if person is not None:
        samples["follow_person"] = person
    context.stage("Mengikuti gerak wajah" if person is not None else "Menentukan giliran bicara", .98)
    result = context.inference("speakers", samples, folder)

    def save(conn):
        row = conn.execute("SELECT revision,content FROM clips WHERE id=? AND project_id=? AND asset_id=?",
                           (clip["id"], job["project_id"], payload["asset"]["id"])).fetchone()
        if not row or row["revision"] != clip["revision"]:
            raise MediaError("Klip berubah saat deteksi. Simpan edit lalu deteksi ulang dari tab Template.")
        if result:
            content = json.loads(row["content"])
            if person is None:
                content["speaker"]["cuts"] = result
            else:
                content["speaker"]["people"][person]["tracking"] = result
            content["speaker"] = SpeakerStyle.model_validate(content["speaker"]).model_dump()
            conn.execute("UPDATE clips SET content=?,revision=revision+1 WHERE id=?", (encode(content), clip["id"]))
        if person is not None:
            message = "Gerak wajah siap ditinjau." if result else "Wajah sulit diikuti pada frame ini. Tambahkan posisi wajah pada frame yang lebih jelas."
        else:
            message = "Sorotan pembicara siap ditinjau." if result else "Giliran bicara belum terbaca jelas. Coba atur titik mulut atau tambahkan sorotan manual."
        return {"message": message, "clip_id": clip["id"]}

    return save


def artifacts(db, context, job, folder, moved):
    kind, payload = job["kind"], job["payload"]
    if kind == "proxy":
        files, info = proxy(db.settings, context, payload["asset"], folder)
    else:
        files, info = render(db.settings, context, payload, folder, preview=kind == "preview")
    directory = "exports" if kind == "export" else "previews"
    return save_artifacts(db, job, files, info, payload.get("title", "clipper"), directory, moved)


def save_artifacts(db, job, files, info, title, directory, moved):
    title = re.sub(r"[^\w-]+", "-", title.strip(), flags=re.U).strip("-")[:55] or "clipper"

    def save(conn):
        result = {}
        for extension, source in files.items():
            file_id = uid()
            name = f"{title}-{job['id'][:8]}.{extension}"
            relative = f"{directory}/{job['id']}-{extension}.{extension}"
            destination = db.settings.path(relative)
            source.replace(destination)
            moved.append(destination)
            conn.execute("INSERT INTO files VALUES(?,?,?,?,?)", (file_id, job["id"], relative, name, extension))
            result[extension] = {"id": file_id, "name": name, "url": f"/api/files/{file_id}"}
        return {"files": result, "media": info}

    return save


def ranking_compilation(db, context, job, folder, moved):
    payload = job["payload"]
    asset = payload["asset"]
    project_id = job["project_id"]
    if not db.settings.path(asset["path"]).is_file():
        raise MediaError("File sumber hilang. Pasangkan kembali file video.")
    context.progress_range = (0, .48)
    options, language, segments, reused = transcribe_asset(db, context, payload, folder)
    if not segments:
        return lambda _: {"message": "Ucapan belum cukup jelas untuk menyusun momen dari transkrip.", "clip_ids": []}
    if not reused:
        with db.connect(write=True) as conn:
            conn.execute("INSERT OR IGNORE INTO transcripts VALUES(?,?,?,?)", (asset["id"], options, language, encode(segments)))

    context.progress_range = (.48, .76)
    with db.connect() as conn:
        cached = conn.execute("SELECT reactions FROM laughter_scans WHERE asset_id=? AND version=?",
                              (asset["id"], SCAN_VERSION)).fetchone()
    if cached is None:
        context.stage("Mendeteksi reaksi tawa di audio", 0)
        reactions = context.inference("laughter", {"asset": asset}, folder)
        with db.connect(write=True) as conn:
            conn.execute("INSERT OR IGNORE INTO laughter_scans VALUES(?,?,?)", (asset["id"], SCAN_VERSION, encode(reactions)))
    else:
        reactions = json.loads(cached["reactions"])

    mode = job["kind"]
    is_random = mode == "random"
    stage = "Mencari hook tiga detik dan momen nyeleneh" if is_random else "Mencocokkan setup, punchline, dan reaksi tawa"
    context.stage(stage, 1)
    moments = select_moments(segments, reactions, asset["info"]["duration_ms"], mode)
    if not moments:
        message = ("Belum ada pembuka kuat dalam tiga detik yang diikuti momen lucu."
                   if is_random else "Belum ada punchline yang diikuti tawa cukup jelas untuk dijadikan klip.")
        return lambda _: {"message": message, "clip_ids": []}

    count = len(moments)
    category = "Random" if is_random else "Lucu"
    title = f"TOP {count} MOMEN {category.upper()}"
    clips = []
    for rank, moment in enumerate(moments, 1):
        start, end = moment["start_ms"], moment["end_ms"]
        label = moment["label"] or f"Momen {rank}"
        captions = [Cue.model_validate(cue) for cue in from_segments(segments, start, end, words=True)]
        clip = ClipInput(title=f"{category} {rank} · {label}", start_ms=start, end_ms=end, tracks={"original": captions})
        rank_clip(clip, title, rank, total=count)
        clip.ranking.label = label
        clips.append(clip)

    context.progress_range = (context.progress_range[1], 1)
    files, info = render(db.settings, context, {
        "source": asset, "clips": [clip.model_dump() for clip in clips],
        "resolution": 720, "aspect_ratio": "9:16", "burn": True, "srt": True,
    }, folder, preview=False)
    output = save_artifacts(db, job, files, info, f"Top-{count}-{category}-{payload['title']}", "exports", moved)

    def save(conn):
        project = conn.execute("SELECT * FROM projects WHERE id=? AND source_id=?", (project_id, asset["id"])).fetchone()
        if not project:
            raise MediaError("File sumber proyek berubah saat membuat ranking.")
        result = output(conn)
        result["clip_ids"] = [insert_clip(conn, project, clip, asset)["id"] for clip in clips]
        result["message"] = f"{count} momen siap. Unduh kompilasi atau buka klip untuk mengedit."
        return result

    return save


def run_job(db, job, stopping):
    folder = db.settings.path(f"tmp/job-{job['id']}")
    context = JobContext(db, job, stopping)
    moved = []
    status, stage, error = "failed", "Pekerjaan gagal", None
    try:
        folder.mkdir()
        if job["kind"] == "analysis":
            save = analyze(db, context, job, folder)
        elif job["kind"] == "caption":
            save = transcribe_clip(db, context, job, folder)
        elif job["kind"] == "translation":
            save = translate(db, context, job, folder)
        elif job["kind"] == "speaker":
            save = speaker_detection(db, context, job, folder)
        elif job["kind"] == "remote":
            save = prepare_remote_clip(db, context, job, folder, moved)
        elif job["kind"] == "youtube":
            save = prepare_youtube(db, context, job, folder, moved)
        elif job["kind"] in RANKING_VERSIONS:
            save = ranking_compilation(db, context, job, folder, moved)
        else:
            save = artifacts(db, context, job, folder, moved)
        context.check(force=True)
        with db.connect(write=True) as conn:
            current = get_job(conn, job["id"])
            if current["cancel_requested"] or current["status"] != "running":
                raise Cancelled
            result = save(conn)
            conn.execute("UPDATE jobs SET status='succeeded',stage='Selesai',progress=1,result=?,updated=? WHERE id=?",
                         (encode(result), time.time(), job["id"]))
        return
    except Cancelled:
        status, stage = "cancelled", "Dibatalkan"
    except (MediaError, Interrupted, RuntimeError) as failure:
        error = str(failure)
        LOG.warning("%s: %s", job["id"], error)
    except Exception:
        LOG.exception("Unhandled error in job %s", job["id"])
        error = "Terjadi kesalahan saat memproses. Periksa log worker dan coba lagi."
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    for path in moved:
        path.unlink(missing_ok=True)
    with db.connect(write=True) as conn:
        current = get_job(conn, job["id"])
        if current["cancel_requested"]:
            status, stage, error = "cancelled", "Dibatalkan", None
        conn.execute("UPDATE jobs SET status=?,stage=?,error=?,updated=? WHERE id=? AND status='running'",
                     (status, stage, error, time.time(), job["id"]))


def cleanup_interrupted(db):
    # The OS lock proves that a previous worker cannot still own a running row.
    with db.connect(write=True) as conn:
        conn.execute("UPDATE jobs SET heartbeat=0 WHERE status='running'")
        expire_jobs(conn)
        for folder in db.settings.path("tmp").glob("job-*"):
            if re.fullmatch(r"job-[a-f0-9]{32}", folder.name):
                shutil.rmtree(folder, ignore_errors=True)
        for location in ("previews", "exports"):
            for path in db.settings.path(location).iterdir():
                if re.fullmatch(r"[a-f0-9]{32}-(mp4|srt)\.(mp4|srt)", path.name) and not conn.execute(
                    "SELECT 1 FROM files WHERE path=?", (f"{location}/{path.name}",),
                ).fetchone():
                    path.unlink(missing_ok=True)
        for path in db.settings.path("sources").glob("*-*.mp4"):
            if re.fullmatch(r"(?:remote|youtube)-[a-f0-9]{32}\.mp4", path.name) and not conn.execute(
                "SELECT 1 FROM assets WHERE path=?", (f"sources/{path.name}",),
            ).fetchone():
                path.unlink(missing_ok=True)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    db = Database(Settings.load())
    db.migrate()
    stopped = False

    def stop(_signal, _frame):
        nonlocal stopped
        stopped = True

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    try:
        with worker_lock(db.settings.path("worker.lock")):
            parent_stopping = supervisor_stop_check() if "--supervised" in sys.argv else None

            def stopping():
                return stopped or (parent_stopping is not None and parent_stopping())

            cleanup_interrupted(db)
            LOG.info("Worker siap")
            while not stopping():
                with db.connect(write=True) as conn:
                    job = claim(conn)
                if job:
                    run_job(db, job, stopping)
                else:
                    time.sleep(0.45)
    except WorkerInUse:
        LOG.error("Worker lain sudah berjalan untuk folder data Clipper ini.")
        sys.exit(1)
    except OSError as error:
        LOG.error("Worker tidak dapat berjalan: %s", error)
        sys.exit(1)


if __name__ == "__main__":
    main()

