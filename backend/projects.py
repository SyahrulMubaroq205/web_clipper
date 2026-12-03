import re
import time
from urllib.parse import parse_qs, urlsplit

from fastapi import HTTPException

from .database import encode, enqueue, record, uid
from .schema import DEFAULT_ASPECT, ClipInput
from .subtitles import from_segments


VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}\Z")


def youtube_id(raw):
    if raw is None or not raw.strip():
        return None
    try:
        url = urlsplit(raw.strip())
        if url.scheme not in {"https", "http"} or url.username or url.password or url.port:
            raise ValueError
        if url.hostname == "youtu.be":
            candidate = url.path.strip("/")
        elif url.hostname in {"youtube.com", "www.youtube.com", "m.youtube.com"}:
            if url.path.rstrip("/") == "/watch":
                candidate = parse_qs(url.query).get("v", [""])[0]
            elif url.path.startswith("/shorts/"):
                candidate = url.path.removeprefix("/shorts/").rstrip("/")
            elif url.path.startswith("/live/"):
                raise HTTPException(422, "Untuk livestream, tunggu rekamannya selesai atau unggah file video final.")
            else:
                raise ValueError
        else:
            raise ValueError
        if VIDEO_ID.fullmatch(candidate):
            return candidate
    except ValueError:
        pass
    raise HTTPException(422, "Masukkan tautan satu video YouTube dari watch, youtu.be, atau Shorts. Playlist saja tidak bisa diproses.")


def project_row(conn, project_id):
    row = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Proyek tidak ditemukan.")
    return row


def get_asset(conn, asset_id, settings):
    if not asset_id:
        return None
    asset = record(conn.execute("SELECT * FROM assets WHERE id=?", (asset_id,)).fetchone(), "info")
    return asset if asset and settings.path(asset["path"]).is_file() else None


def need_source(conn, project, settings):
    source = get_asset(conn, project["source_id"], settings)
    if source is None:
        raise HTTPException(409, "Butuh file sumber. Pasangkan kembali file video yang tersimpan di laptop.")
    return source


def proxy_file(conn, asset_id, settings):
    row = conn.execute(
        "SELECT f.* FROM files f JOIN jobs j ON f.job_id=j.id WHERE j.kind='proxy' AND j.status='succeeded' "
        "AND json_extract(j.payload,'$.asset.id')=? AND f.kind='mp4' ORDER BY j.updated DESC LIMIT 1",
        (asset_id,),
    ).fetchone()
    return row if row and settings.path(row["path"]).is_file() else None


def ensure_proxy(conn, project_id, asset, settings):
    if not asset["info"]["browser_ready"] and not proxy_file(conn, asset["id"], settings):
        payload = {"asset": asset}
        # Proxy media is shared between projects that reference the same asset.
        if not conn.execute(
            "SELECT id FROM jobs WHERE kind='proxy' AND status IN ('queued','running') AND json_extract(payload,'$.asset.id')=?",
            (asset["id"],),
        ).fetchone():
            return enqueue(conn, project_id, "proxy", payload)
    return None


def public_asset(conn, asset, settings):
    if asset is None:
        return None
    return {
        "id": asset["id"], "name": asset["name"], "bytes": asset["bytes"], **asset["info"],
        "url": f"/api/media/{asset['id']}" if asset["info"]["browser_ready"] or proxy_file(conn, asset["id"], settings) else None,
    }


def split_asset(conn, project_id, asset_id, settings):
    if conn.execute("SELECT 1 FROM project_split_assets WHERE project_id=? AND asset_id=?", (project_id, asset_id)).fetchone():
        return get_asset(conn, asset_id, settings)
    return None


def project_split_assets(conn, project_id, settings):
    rows = conn.execute(
        "SELECT a.* FROM assets a JOIN project_split_assets p ON p.asset_id=a.id WHERE p.project_id=? ORDER BY a.name,a.id",
        (project_id,),
    )
    sources = [record(row, "info") for row in rows]
    return [public_asset(conn, asset, settings) for asset in sources if settings.path(asset["path"]).is_file()]


def public_clip(row):
    value = record(row, "content")
    value["content"]["composition"].setdefault("aspect_ratio", DEFAULT_ASPECT)
    return {**value["content"], "id": value["id"], "revision": value["revision"], "position": value["position"]}


def clip_row(conn, project_id, clip_id):
    row = conn.execute(
        "SELECT c.* FROM clips c JOIN projects p ON p.id=c.project_id AND p.source_id=c.asset_id "
        "WHERE c.id=? AND c.project_id=?", (clip_id, project_id),
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Klip tidak ditemukan.")
    return row


def source_clips(conn, project):
    return conn.execute("SELECT * FROM clips WHERE project_id=? AND asset_id=? ORDER BY position,id",
                        (project["id"], project["source_id"])).fetchall()


def archived_sources(conn, project, settings):
    rows = conn.execute(
        "SELECT a.id,a.name,a.path,count(*) AS clip_count FROM clips c JOIN assets a ON a.id=c.asset_id "
        "WHERE c.project_id=? AND c.asset_id IS NOT ? GROUP BY a.id ORDER BY a.name,a.id",
        (project["id"], project["source_id"]),
    )
    return [{"id": row["id"], "name": row["name"], "clip_count": row["clip_count"]}
            for row in rows if settings.path(row["path"]).is_file()]


def analysis(conn, project_id, source_id):
    row = conn.execute(
        "SELECT a.language,a.message,a.candidates,t.segments FROM analyses a JOIN transcripts t "
        "ON (a.asset_id=t.asset_id AND a.settings=t.settings) WHERE a.project_id=? AND a.asset_id=?",
        (project_id, source_id),
    ).fetchone()
    return record(row, "candidates", "segments")


def snapshot(conn, project, settings):
    source = get_asset(conn, project["source_id"], settings)
    result = analysis(conn, project["id"], source["id"]) if source else None
    reusable = bool(project["youtube_id"] and source and conn.execute(
        "SELECT 1 FROM youtube_sources WHERE youtube_id=? AND asset_id=?", (project["youtube_id"], source["id"]),
    ).fetchone())
    if result:
        result.pop("segments")
    return {
        "id": project["id"], "title": project["title"], "youtube_id": project["youtube_id"],
        "youtube_source_reusable": reusable,
        "source": public_asset(conn, source, settings),
        "archived_sources": archived_sources(conn, project, settings),
        "camera": public_asset(conn, get_asset(conn, project["camera_id"], settings), settings),
        "split_assets": project_split_assets(conn, project["id"], settings),
        "needs_source": source is None, "camera_missing": bool(project["camera_id"] and not get_asset(conn, project["camera_id"], settings)),
        "clips": [public_clip(row) for row in source_clips(conn, project)],
        "analysis": result, "created": project["created"], "updated": project["updated"],
    }


def touch(conn, project_id):
    conn.execute("UPDATE projects SET updated=? WHERE id=?", (time.time(), project_id))


def forget_youtube_source(conn, project):
    if project["youtube_id"] and project["source_id"]:
        conn.execute("DELETE FROM youtube_sources WHERE youtube_id=? AND asset_id=?", (project["youtube_id"], project["source_id"]))


def require_current_source(project, expected_asset_id):
    if project["source_id"] != expected_asset_id:
        raise HTTPException(409, "File sumber sudah berubah. Muat ulang proyek dan coba lagi.")


def change_source(conn, project, asset_id):
    if project["source_id"] == asset_id:
        return
    forget_youtube_source(conn, project)
    now = time.time()
    # Analysis and import jobs follow the active source. Render jobs already capture their inputs.
    conn.execute(
        "UPDATE jobs SET cancel_requested=1,status=CASE WHEN status='queued' THEN 'cancelled' ELSE status END,"
        "stage='File sumber berubah',updated=? WHERE project_id=? AND kind IN ('analysis','caption','remote','youtube','funny','random') "
        "AND status IN ('queued','running') AND cancel_requested=0", (now, project["id"]),
    )
    conn.execute("UPDATE projects SET source_id=?,updated=? WHERE id=?", (asset_id, now, project["id"]))


def detach_source(conn, project, expected_asset_id):
    require_current_source(project, expected_asset_id)
    change_source(conn, project, None)


def validate_clip(clip: ClipInput, source):
    duration = source["info"]["duration_ms"]
    if clip.end_ms > duration or any(cue.end_ms > duration for track in clip.tracks.values() for cue in track):
        raise HTTPException(422, "Batas klip dan caption harus berada di dalam durasi video sumber.")
    if not clip.title.strip() or any(not cue.text.strip() for track in clip.tracks.values() for cue in track):
        raise HTTPException(422, "Judul dan isi caption tidak boleh kosong.")


def insert_clip(conn, project, clip, source):
    validate_clip(clip, source)
    content = clip.model_dump()
    result = analysis(conn, project["id"], source["id"])
    if not clip.tracks and result:
        content["tracks"]["original"] = from_segments(result["segments"], clip.start_ms, clip.end_ms, words=bool(clip.ranking))
    position = conn.execute("SELECT COALESCE(MAX(position),-1)+1 FROM clips WHERE project_id=? AND asset_id=?",
                            (project["id"], source["id"])).fetchone()[0]
    clip_id = uid()
    conn.execute("INSERT INTO clips(id,project_id,asset_id,position,content) VALUES(?,?,?,?,?)",
                 (clip_id, project["id"], source["id"], position, encode(content)))
    touch(conn, project["id"])
    return public_clip(clip_row(conn, project["id"], clip_id))

