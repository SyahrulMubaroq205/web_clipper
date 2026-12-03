import hashlib
import json
import sqlite3
import   time
from contextlib import contextmanager
from uuid import uuid4

from .config import Settings


ACTIVE = ("queued", "running")
LEASE_SECONDS = 45

MIGRATIONS = (
    """
    CREATE TABLE assets (
        id TEXT PRIMARY KEY, path TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
        digest TEXT NOT NULL, bytes INTEGER NOT NULL, info TEXT NOT NULL
    );
    CREATE TABLE youtube_sources (
        youtube_id TEXT PRIMARY KEY, asset_id TEXT NOT NULL REFERENCES assets(id)
    );
    CREATE TABLE projects (
        id TEXT PRIMARY KEY, title TEXT NOT NULL, youtube_id TEXT,
        source_id TEXT REFERENCES assets(id), camera_id TEXT REFERENCES assets(id),
        created REAL NOT NULL, updated REAL NOT NULL
    );
    CREATE TABLE transcripts (
        asset_id TEXT NOT NULL REFERENCES assets(id), settings TEXT NOT NULL,
        language TEXT, segments TEXT NOT NULL, PRIMARY KEY (asset_id, settings)
    );
    CREATE TABLE analyses (
        project_id TEXT PRIMARY KEY REFERENCES projects(id),
        asset_id TEXT NOT NULL REFERENCES assets(id), settings TEXT NOT NULL,
        language TEXT, message TEXT NOT NULL, candidates TEXT NOT NULL,
        FOREIGN KEY (asset_id, settings) REFERENCES transcripts(asset_id, settings)
    );
    CREATE TABLE clips (
        id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
        position INTEGER NOT NULL, revision INTEGER NOT NULL DEFAULT 0, content TEXT NOT NULL
    );
    CREATE INDEX clips_project ON clips(project_id, position);
    CREATE TABLE jobs (
        id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
        kind TEXT NOT NULL, payload TEXT NOT NULL, fingerprint TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('queued','running','succeeded','failed','cancelled')),
        stage TEXT NOT NULL, progress REAL, error TEXT, result TEXT, retry_of TEXT REFERENCES jobs(id),
        cancel_requested INTEGER NOT NULL DEFAULT 0, heartbeat REAL, created REAL NOT NULL, updated REAL NOT NULL
    );
    CREATE UNIQUE INDEX jobs_active ON jobs(project_id, kind, fingerprint) WHERE status IN ('queued','running');
    CREATE INDEX jobs_queue ON jobs(status, created);
    CREATE INDEX jobs_project ON jobs(project_id, created DESC);
    CREATE TABLE files (
        id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id),
        path TEXT NOT NULL UNIQUE, name TEXT NOT NULL, kind TEXT NOT NULL,
        UNIQUE(job_id, kind)
    );
    """,
    """
    ALTER TABLE clips ADD COLUMN asset_id TEXT REFERENCES assets(id);
    UPDATE clips SET asset_id = (SELECT source_id FROM projects WHERE projects.id = clips.project_id);
    CREATE INDEX clips_project_asset ON clips(project_id, asset_id, position);
    CREATE TABLE analyses_by_asset (
        project_id TEXT NOT NULL REFERENCES projects(id),
        asset_id TEXT NOT NULL REFERENCES assets(id), settings TEXT NOT NULL,
        language TEXT, message TEXT NOT NULL, candidates TEXT NOT NULL,
        PRIMARY KEY (project_id, asset_id),
        FOREIGN KEY (asset_id, settings) REFERENCES transcripts(asset_id, settings)
    );
    INSERT INTO analyses_by_asset SELECT project_id, asset_id, settings, language, message, candidates FROM analyses;
    DROP TABLE analyses;
    ALTER TABLE analyses_by_asset RENAME TO analyses;
    """,
    """
    CREATE TABLE project_split_assets (
        project_id TEXT NOT NULL REFERENCES projects(id),
        asset_id TEXT NOT NULL REFERENCES assets(id),
        PRIMARY KEY (project_id,asset_id)
    );
    """,
    """
    CREATE TABLE laughter_scans (
        asset_id TEXT NOT NULL REFERENCES assets(id),
        version INTEGER NOT NULL,
        reactions TEXT NOT NULL,
        PRIMARY KEY (asset_id, version)
    );
    """,
)


def uid() -> str:
    return uuid4().hex


def encode(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def fingerprint(payload: dict) -> str:
    return hashlib.sha256(encode(payload).encode()).hexdigest()


def record(row, *json_keys):
    if row is None:
        return None
    result = dict(row)
    for key in json_keys:
        if result[key] is not None:
            result[key] = json.loads(result[key])
    return result


class Database:
    def __init__(self, settings: Settings):
        self.settings = settings

    @contextmanager
    def connect(self, *, write=False):
        conn = sqlite3.connect(self.settings.database, timeout=15, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            if write:
                conn.execute("BEGIN IMMEDIATE")
            yield conn
            if write:
                conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def migrate(self):
        self.settings.prepare()
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
        with self.connect(write=True) as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version > len(MIGRATIONS):
                raise RuntimeError("Database ini dibuat dengan versi Clipper yang lebih baru")
            for index, script in enumerate(MIGRATIONS[version:], version + 1):
                for statement in script.split(";"):
                    if statement.strip():
                        conn.execute(statement)
                conn.execute(f"PRAGMA user_version={index}")


def get_job(conn, job_id):
    return record(conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone(), "payload", "result")


def enqueue(conn, project_id, kind, payload, *, retry_of=None):
    key = fingerprint(payload)
    existing = conn.execute(
        "SELECT id FROM jobs WHERE project_id=? AND kind=? AND fingerprint=? AND status IN ('queued','running')",
        (project_id, kind, key),
    ).fetchone()
    if existing:
        return get_job(conn, existing["id"])
    job_id, now = uid(), time.time()
    conn.execute(
        "INSERT INTO jobs(id,project_id,kind,payload,fingerprint,status,stage,retry_of,created,updated) "
        "VALUES(?,?,?,?,?,'queued','Menunggu worker',?,?,?)",
        (job_id, project_id, kind, encode(payload), key, retry_of, now, now),
    )
    return get_job(conn, job_id)


def expire_jobs(conn):
    now = time.time()
    rows = conn.execute(
        "SELECT id FROM jobs WHERE status='running' AND heartbeat<?", (now - LEASE_SECONDS,),
    ).fetchall()
    for row in rows:
        conn.execute(
            "UPDATE jobs SET status=CASE WHEN cancel_requested THEN 'cancelled' ELSE 'failed' END, "
            "stage='Worker terputus', error=CASE WHEN cancel_requested THEN NULL "
            "ELSE 'Worker berhenti saat memproses. Jalankan worker dan coba lagi.' END, updated=? WHERE id=?",
            (now, row["id"]),
        )
    return [row["id"] for row in rows]


def claim(conn):
    row = conn.execute("SELECT id FROM jobs WHERE status='queued' ORDER BY created,id LIMIT 1").fetchone()
    if row is None:
        return None
    now = time.time()
    conn.execute(
        "UPDATE jobs SET status='running',stage='Menyiapkan pekerjaan',heartbeat=?,updated=? WHERE id=?",
        (now, now, row["id"]),
    )
    return get_job(conn, row["id"])


def public_job(job):
    result = {key: job[key] for key in (
        "id", "project_id", "kind", "status", "stage", "progress", "error", "result",
        "cancel_requested", "created", "updated",
    )}
    if job["kind"] in {"analysis", "funny", "random"}:
        result["asset_id"] = job["payload"]["asset"]["id"]
    if job["kind"] == "speaker":
        result["clip_id"] = job["payload"]["clip"]["id"]
    if job["kind"] == "caption":
        payload = job["payload"]
        result.update(asset_id=payload["asset"]["id"], clip_id=payload["clip_id"],
                      range={key: payload[key] for key in ("start_ms", "end_ms")})
        if result["result"] is not None:
            result["result"] = {key: value for key, value in result["result"].items() if key != "cues"}
    return result

