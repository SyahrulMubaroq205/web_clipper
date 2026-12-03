import hashlib
import shutil
import sys
from contextlib import suppress
from importlib.util import find_spec

from fastapi import HTTPException

from .database import encode, enqueue, get_job, uid
from .media import DISK_RESERVE, MediaError, probe, require_space
from .moments import RANKING_VERSIONS
from .projects import VIDEO_ID, ensure_proxy, get_asset, project_row, touch


MIB = 1024 ** 2


def queue_youtube(conn, project, operation, options, *, retry_of=None):
    if not VIDEO_ID.fullmatch(project["youtube_id"] or ""):
        raise HTTPException(409, "Pasangkan file video dari perangkat untuk mulai memproses.")
    project_id = project["id"]
    payload = {"video_id": project["youtube_id"], "operation": operation, "options": options}
    active = conn.execute(
        "SELECT id FROM jobs WHERE project_id=? AND kind='youtube' AND status IN ('queued','running')",
        (project_id,),
    ).fetchone()
    if active:
        job = get_job(conn, active["id"])
        if job["payload"] == payload and not job["cancel_requested"]:
            return job
        raise HTTPException(409, "Sumber YouTube sedang disiapkan. Coba lagi setelah selesai.")
    return enqueue(conn, project_id, "youtube", payload, retry_of=retry_of)


def prepare_youtube(db, context, job, folder, moved):
    settings = db.settings
    payload = job["payload"]
    video_id = payload["video_id"]
    with db.connect() as conn:
        project = project_row(conn, job["project_id"])
        if project["youtube_id"] != video_id or get_asset(conn, project["source_id"], settings):
            raise MediaError("Sumber proyek sudah berubah. Buka proyek lalu klik proses lagi.")
        previous_source = project["source_id"]
    if not VIDEO_ID.fullmatch(video_id):
        raise MediaError("Link video YouTube tidak valid.")
    if not find_spec("yt_dlp") or not find_spec("yt_dlp_ejs"):
        raise MediaError("Pengunduh YouTube belum terpasang. Jalankan .\\setup.ps1 -SkipModels di laptop host.")
    node = shutil.which("node")
    if not node:
        raise MediaError("Impor YouTube membutuhkan Node.js 22 atau lebih baru di laptop host.")

    require_space(settings.data)
    limit = min(settings.upload_limit, shutil.disk_usage(settings.data).free - DISK_RESERVE)
    last_reported = 0

    def check_download():
        nonlocal last_reported
        require_space(settings.data)
        length = 0
        for path in folder.glob("source.*"):
            with suppress(FileNotFoundError):
                length += path.stat().st_size
        if length > limit * 2:
            raise MediaError("Ukuran video YouTube melebihi batas penyimpanan Clipper.")
        if length >= last_reported + 8 * MIB:
            last_reported = length
            context.stage(f"Mengambil video dari YouTube ({length // MIB} MB)")

    context.stage("Mengambil video dari YouTube")
    command = [
        sys.executable, "-m", "yt_dlp",
        "--ignore-config", "--no-plugin-dirs", "--no-playlist", "--no-cache-dir", "--use-extractors", "youtube",
        "--no-js-runtimes", "--js-runtimes", f"node:{node}",
        "--ffmpeg-location", shutil.which(settings.ffmpeg) or settings.ffmpeg,
        "--socket-timeout", "15", "--retries", "2", "--fragment-retries", "2", "--abort-on-unavailable-fragments",
        "--match-filter", "!is_live & live_status !=? is_upcoming", "--max-filesize", str(limit),
        "--format", "bv[ext=mp4][vcodec^=avc1]+ba[ext=m4a]/b[ext=mp4][vcodec^=avc1]/bv+ba/b",
        "--format-sort", "res:720", "--merge-output-format", "mp4", "--remux-video", "mp4",
        "--no-progress", "--output", "source.%(ext)s", "--", f"https://www.youtube.com/watch?v={video_id}",
    ]
    context.run(
        command, folder, poll=check_download,
        failure_message="Video tidak bisa diambil dari YouTube. Coba lagi atau pasangkan MP4 dari perangkat.",
    )
    target = folder / "source.mp4"
    if not target.is_file():
        raise MediaError("YouTube tidak menyediakan file untuk diimpor. Periksa apakah video publik, sudah selesai, dan ukurannya sesuai batas.")
    context.stage("Memeriksa file sumber")
    length = target.stat().st_size
    if length > limit:
        raise MediaError("Ukuran video YouTube melebihi batas penyimpanan Clipper.")
    info = probe(settings, target)
    if info["audio_stream"] is None:
        raise MediaError("File dari YouTube tidak memiliki trek audio. Pasangkan file yang memiliki audio.")
    checksum = hashlib.sha256()
    with target.open("rb") as data:
        while block := data.read(4 * MIB):
            checksum.update(block)
            context.check()

    def save(conn):
        project = project_row(conn, job["project_id"])
        if project["youtube_id"] != video_id or project["source_id"] != previous_source:
            raise MediaError("Sumber proyek sudah berubah. Buka proyek lalu klik proses lagi.")
        asset_id = uid()
        relative = f"sources/youtube-{job['id']}.mp4"
        name = f"{project['title']}.mp4"
        path = settings.path(relative)
        target.replace(path)
        moved.append(path)
        conn.execute("INSERT INTO assets VALUES(?,?,?,?,?,?)", (asset_id, relative, name, checksum.hexdigest(), length, encode(info)))
        conn.execute("UPDATE projects SET source_id=? WHERE id=?", (asset_id, project["id"]))
        touch(conn, project["id"])
        asset = get_asset(conn, asset_id, settings)
        ensure_proxy(conn, project["id"], asset, settings)
        operation = payload["operation"]
        options = {"asset": asset, **payload["options"]}
        if operation in RANKING_VERSIONS:
            options.update(title=project["title"], algorithm=RANKING_VERSIONS[operation])
        followup = enqueue(conn, project["id"], operation, options)
        return {"message": "Sumber YouTube siap. Pemrosesan klip masuk antrean.", "next_job_id": followup["id"]}

    return save
