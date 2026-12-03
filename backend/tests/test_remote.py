import http.client
import re
import subprocess
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from backend.config import Settings
from backend.database import Database, claim, enqueue, get_job, uid
from backend.media import MediaError
from backend.remote import RangeSource, public_addresses
from backend.schema import ProjectInput
from backend.worker import run_job


@contextmanager
def fixture_server(path):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            if self.path == "/private-redirect":
                self.send_response(302)
                self.send_header("Location", "https://127.0.0.1/private.mp4")
                self.end_headers()
                return
            if self.path == "/no-range":
                self.send_response(200)
                self.end_headers()
                return
            match = re.fullmatch(r"bytes=(\d+)-(\d+)", self.headers.get("Range", ""))
            if not match:
                self.send_error(416)
                return
            start, end = map(int, match.groups())
            total = path.stat().st_size
            if start > end or end >= total:
                self.send_error(416)
                return
            self.send_response(206)
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
            self.send_header("ETag", '"fixture"')
            self.end_headers()
            with path.open("rb") as input_file:
                input_file.seek(start)
                self.wfile.write(input_file.read(end - start + 1))

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        serve = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        serve.start()
        try:
            # Use the local fixture for transport. The production worker always verifies the public destination and TLS.
            with patch("backend.remote.public_addresses", return_value=["8.8.8.8"]), patch(
                "backend.remote.PinnedHTTPSConnection", side_effect=lambda *_args: http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5),
            ):
                yield
        finally:
            server.shutdown()
            serve.join()


class RemoteImportTest(unittest.TestCase):
    def test_validates_source_before_io(self):
        for url in ("http://example.com/video.mp4", "https://127.0.0.1/file", "https://[::1]/file",
                    "https://user@media.example/file", "https://www.youtube.com/watch?v=WxFliJRKMZk"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                ProjectInput(remote={"url": url, "start_ms": 0, "end_ms": 1000})
        fake_dns = [(None, None, None, "", ("192.168.1.9", 443))]
        with patch("backend.remote.socket.getaddrinfo", return_value=fake_dns), self.assertRaisesRegex(MediaError, "internet publik"):
            public_addresses("video.example", 443)

    def test_rejects_full_responses_and_private_redirects(self):
        with fixture_server(Path("unused.mp4")):
            with self.assertRaisesRegex(MediaError, "HTTP Range"):
                RangeSource("https://video.example/no-range", 4096)
            with self.assertRaisesRegex(MediaError, "HTTPS publik"):
                RangeSource("https://video.example/private-redirect", 4096)

    def test_imports_only_selected_part_into_project(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            settings = replace(Settings.load(), data=folder / "data", models=folder / "models")
            source = folder / "source.mp4"
            subprocess.run([settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                            "color=red:s=640x360:r=30:d=24,drawbox=color=blue:t=fill:enable='gte(t,10)'",
                            "-f", "lavfi", "-i", "sine=frequency=540:sample_rate=48000:duration=24",
                            "-c:v", "libx264", "-preset", "ultrafast", "-g", "30", "-b:v", "4M", "-minrate", "4M",
                            "-maxrate", "4M", "-bufsize", "4M", "-x264-params", "nal-hrd=cbr", "-c:a", "aac", str(source)],
                           check=True, timeout=30)
            db = Database(settings)
            db.migrate()
            project_id, now = uid(), time.time()
            with db.connect(write=True) as conn:
                conn.execute("INSERT INTO projects(id,title,created,updated) VALUES(?,?,?,?)", (project_id, "Uji Range", now, now))
                enqueue(conn, project_id, "remote", {"url": "https://video.example/file.mp4", "start_ms": 12500, "end_ms": 14500})
                job = claim(conn)
            with fixture_server(source):
                run_job(db, job, lambda: False)
            with db.connect() as conn:
                done = get_job(conn, job["id"])
                self.assertEqual(done["status"], "succeeded", done)
                self.assertLess(done["result"]["downloaded_bytes"], source.stat().st_size / 2)
                self.assertEqual(done["result"]["source_bytes"], source.stat().st_size)
                asset = conn.execute("SELECT a.path,a.bytes FROM assets a JOIN projects p ON a.id=p.source_id WHERE p.id=?", (project_id,)).fetchone()
                self.assertLess(asset["bytes"], source.stat().st_size / 2)
                self.assertEqual(conn.execute("SELECT count(*) FROM clips WHERE project_id=?", (project_id,)).fetchone()[0], 1)
                result = settings.path(asset["path"])
            pixel = subprocess.check_output([settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-i", str(result),
                                             "-vf", "crop=2:2:8:8", "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"])
            self.assertGreater(pixel[2], 150, pixel)
            self.assertLess(pixel[0], 40, pixel)


if __name__ == "__main__":
    unittest.main()
