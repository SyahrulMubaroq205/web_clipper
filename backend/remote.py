import hashlib
import http.client
import re
import shutil
import socket
import ssl
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urljoin

from .database import encode, uid
from .media import DISK_RESERVE, MediaError, ffmpeg_base, probe, require_space, seconds, video_options
from .media_urls import is_public_ip, media_url
from .projects import insert_clip, project_row
from .schema import ClipInput


BUFFER_SIZE = 256 * 1024
NETWORK_TIMEOUT = 8
REDIRECT_STATUSES = {301, 302, 303, 307, 308}
HTTP_RANGE = re.compile(r"bytes=(\d{1,19})-(\d{0,19})\Z")
CONTENT_RANGE = re.compile(r"bytes (\d{1,19})-(\d{1,19})/(\d{1,19})\Z")


def public_addresses(host, port):
    items = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    addresses = list(dict.fromkeys(item[4][0] for item in items))
    if not addresses or any(not is_public_ip(address) for address in addresses):
        raise MediaError("URL file harus menuju alamat internet publik.")
    return sorted(addresses, key=lambda value: ":" in value)


class PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host, port, addresses, tls):
        super().__init__(host, port, timeout=NETWORK_TIMEOUT, context=tls)
        self.addresses = addresses
        self.tls = tls

    def connect(self):
        # Keep certificate verification on the hostname and connect only to an IP checked above.
        deadline = time.monotonic() + NETWORK_TIMEOUT
        for index, address in enumerate(self.addresses):
            try:
                sock = socket.create_connection((address, self.port), max(0.1, deadline - time.monotonic()))
            except OSError:
                if index == len(self.addresses) - 1 or time.monotonic() >= deadline:
                    raise
                continue
            try:
                self.sock = self.tls.wrap_socket(sock, server_hostname=self.host)
            except BaseException:
                sock.close()
                raise
            return


class RangeSource:
    def __init__(self, url, budget):
        self.tls = ssl.create_default_context()
        self.budget = budget
        self.transferred = 0
        self.lock = threading.Lock()
        self.connection = None
        self.path = ""
        self.validator = None
        self.total = None
        try:
            self.discover(url)
        except BaseException:
            self.close()
            raise

    def discover(self, url):
        for _ in range(4):
            try:
                parts = media_url(url)
                host, port = parts.hostname, parts.port or 443
                addresses = public_addresses(host, port)
            except ValueError as error:
                raise MediaError(str(error)) from None
            except OSError as error:
                raise MediaError("Alamat file MP4 tidak dapat ditemukan.") from error
            self.connection = PinnedHTTPSConnection(host, port, addresses, self.tls)
            self.path = parts.path or "/"
            if parts.query:
                self.path += f"?{parts.query}"
            with self.request(0, 0) as response:
                if response.status not in REDIRECT_STATUSES:
                    self.read_response(response, 0, 0)
                    tag = response.getheader("ETag")
                    self.validator = tag if tag and not tag.startswith("W/") else response.getheader("Last-Modified")
                    return
                destination = response.getheader("Location")
            self.close()
            if not destination:
                break
            url = urljoin(url, destination)
        raise MediaError("Tautan MP4 dialihkan terlalu sering. Gunakan alamat file langsung.")

    def request(self, start, end):
        headers = {"Range": f"bytes={start}-{end}", "Accept-Encoding": "identity"}
        if self.validator:
            headers["If-Range"] = self.validator
        try:
            self.connection.request("GET", self.path, headers=headers)
            return self.connection.getresponse()
        except (OSError, http.client.HTTPException) as error:
            raise MediaError("Koneksi ke sumber MP4 terputus atau melebihi batas waktu.") from error

    def read_response(self, response, start, end):
        if response.status == 200:
            raise MediaError("File berubah atau server sumber tidak mendukung HTTP Range. Gunakan tautan MP4 lain.")
        if response.status != 206:
            raise MediaError(f"Server sumber menolak pembacaan file (HTTP {response.status}). Periksa tautan dan izinnya.")
        match = CONTENT_RANGE.fullmatch(response.getheader("Content-Range", ""))
        expected = end - start + 1
        if match:
            first, last, total = map(int, match.groups())
        if (not match or first != start or last != end or not end < total < 2**63
                or (self.total is not None and total != self.total)
                or response.getheader("Content-Encoding", "identity").lower() != "identity"
                or response.getheader("Content-Length", str(expected)) != str(expected)):
            raise MediaError("Server sumber mengirim rentang file yang tidak valid.")
        try:
            data = response.read(expected)
        except (OSError, http.client.HTTPException) as error:
            raise MediaError("Pembacaan rentang file MP4 terputus.") from error
        if len(data) != expected:
            raise MediaError("Server sumber tidak mengirim seluruh rentang yang diminta.")
        self.total = total
        self.transferred += len(data)
        return data

    def read(self, start, end):
        with self.lock:
            if self.transferred + end - start + 1 > self.budget:
                raise MediaError("Transfer dari sumber mencapai batas ukuran. Pilih rentang klip yang lebih pendek.")
            with self.request(start, end) as response:
                return self.read_response(response, start, end)

    def close(self):
        if self.connection:
            self.connection.close()


class RangeBridge(ThreadingHTTPServer):
    daemon_threads = False

    def __init__(self, source):
        self.source = source
        self.stop = threading.Event()
        self.key = f"/{uid()}.mp4"
        self.failure = None
        super().__init__(("127.0.0.1", 0), RangeHandler)

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_port}{self.key}"


class RangeHandler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(NETWORK_TIMEOUT)
        self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, BUFFER_SIZE)

    def log_message(self, _format, *_args):
        pass

    def do_HEAD(self):
        self.serve_file(body=False)

    def do_GET(self):
        self.serve_file(body=True)

    def serve_file(self, *, body):
        bridge = self.server
        if self.path != bridge.key:
            self.send_error(404)
            return
        total = bridge.source.total
        raw = self.headers.get("Range")
        match = HTTP_RANGE.fullmatch(raw) if raw else None
        start = int(match[1]) if match else 0
        end = min(int(match[2]), total - 1) if match and match[2] else total - 1
        if (raw and not match) or start > end:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{total}")
            self.end_headers()
            return
        try:
            self.send_response(206 if match else 200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            if match:
                self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
            self.end_headers()
            while body and start <= end and not bridge.stop.is_set() and bridge.failure is None:
                last = min(start + BUFFER_SIZE - 1, end)
                self.wfile.write(bridge.source.read(start, last))
                start = last + 1
        except OSError:
            # FFmpeg closes the previous HTTP request when it seeks to another position.
            pass
        except MediaError as error:
            bridge.failure = error


@contextmanager
def range_bridge(source):
    with RangeBridge(source) as bridge:
        thread = threading.Thread(target=bridge.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        thread.start()
        try:
            yield bridge
        finally:
            bridge.stop.set()
            bridge.shutdown()
            thread.join()


def prepare_remote_clip(db, context, job, folder, moved):
    settings, selection = db.settings, job["payload"]
    with db.connect() as conn:
        if project_row(conn, job["project_id"])["source_id"]:
            raise MediaError("File sumber proyek sudah terpasang.")
    context.stage("Memeriksa URL file MP4")
    require_space(settings.data)
    file_limit = min(settings.upload_limit, shutil.disk_usage(settings.data).free - DISK_RESERVE)
    duration = selection["end_ms"] - selection["start_ms"]
    target = folder / "source.mp4"
    source = RangeSource(selection["url"], settings.upload_limit)
    try:
        with range_bridge(source) as bridge:
            context.stage("Membaca bagian video yang diperlukan", 0)
            command = ffmpeg_base(settings) + [
                "-protocol_whitelist", "http,tcp", "-rw_timeout", "20000000", "-seekable", "1",
                "-probesize", "262144", "-analyzeduration", "500000",
                "-f", "mov", "-enable_drefs", "0", "-threads", str(settings.threads),
                "-ss", seconds(selection["start_ms"]), "-i", bridge.url,
                "-map", "0:V:0", "-map", "0:a:0?", "-map_metadata", "-1", "-map_chapters", "-1",
                "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p", "-t", seconds(duration),
                "-c:a", "aac", "-b:a", "160k", "-fs", str(file_limit),
            ] + video_options(settings, 19) + [target.name]
            try:
                context.run(command, folder, expected=duration / 1000, progress=True)
            except MediaError:
                if bridge.failure:
                    raise bridge.failure from None
                raise MediaError("URL tidak menghasilkan klip MP4. Periksa format file dan rentang waktunya.") from None
            if bridge.failure:
                raise bridge.failure
    finally:
        source.close()

    context.stage("Memeriksa potongan MP4", 0.98)
    try:
        info = probe(settings, target)
    except MediaError as error:
        raise MediaError("Potongan kosong atau tidak terbaca. Pilih rentang di dalam durasi video.") from error
    if info["duration_ms"] < duration - max(100, 2000 / (info["fps"] or 30)):
        raise MediaError("Potongan lebih pendek dari rentang yang diminta. Periksa durasi video atau batas transfer.")
    length = target.stat().st_size
    if length >= settings.upload_limit:
        raise MediaError("Ukuran potongan mencapai batas file. Pilih rentang yang lebih pendek.")
    with target.open("rb") as data:
        digest = hashlib.file_digest(data, "sha256").hexdigest()

    def save(conn):
        project = project_row(conn, job["project_id"])
        if project["source_id"]:
            raise MediaError("File sumber proyek sudah terpasang.")
        asset_id, relative = uid(), f"sources/remote-{job['id']}.mp4"
        path = settings.path(relative)
        target.replace(path)
        moved.append(path)
        conn.execute("INSERT INTO assets VALUES(?,?,?,?,?,?)", (asset_id, relative, "Potongan dari link.mp4", digest, length, encode(info)))
        conn.execute("UPDATE projects SET source_id=? WHERE id=?", (asset_id, project["id"]))
        clip = insert_clip(conn, project, ClipInput(title="Klip dari link", start_ms=0, end_ms=info["duration_ms"]), {"id": asset_id, "info": info})
        return {"message": "Potongan siap diedit.", "clip_id": clip["id"], "downloaded_bytes": source.transferred, "source_bytes": source.total}

    return save
