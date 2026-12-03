"""Exercise the real HTTP API, worker and FFmpeg using disposable project data."""

import argparse
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import requests

from backend.config import ROOT, Settings
from backend.media import probe


@contextmanager
def process(args, env, stream):
    child = subprocess.Popen([sys.executable, *args], cwd=ROOT, env=env, stdin=subprocess.PIPE,
                             stdout=stream, stderr=stream)
    try:
        yield child
    finally:
        child.stdin.close()
        try:
            child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            child.terminate()
            child.wait(timeout=5)


def wait_for(operation, *, timeout=120):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        try:
            if result := operation():
                return result
        except requests.ConnectionError:
            pass
        time.sleep(0.18)
    raise AssertionError(f"Timed out after {timeout}s")


class Harness:
    def __init__(self, origin, settings):
        self.origin = origin
        self.settings = settings
        self.session = requests.Session()
        self.session.trust_env = False

    def call(self, method, path, *, status=None, **kwargs):
        response = self.session.request(method, f"{self.origin}/api{path}", timeout=40, **kwargs)
        assert response.status_code == status if status else response.ok, (method, path, response.status_code, response.text[:300])
        return response

    def upload(self, project, path, role="source", **options):
        with path.open("rb") as video:
            return self.call("PUT", f"{project}/media/{role}", params={"filename": path.name, **options}, data=video).json()

    def job(self, value, status="succeeded", timeout=120):
        job_id = value["id"]

        def check():
            job = self.call("GET", f"/jobs/{job_id}").json()
            return job if job["status"] not in {"queued", "running"} else None

        result = wait_for(check, timeout=timeout)
        assert result["status"] == status, result
        return result

    def fixture(self, path, video, *, audio=False):
        command = [self.settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", video]
        if audio:
            command += ["-f", "lavfi", "-i", "sine=frequency=540:sample_rate=48000", "-c:a", "aac", "-shortest"]
        if path.suffix == ".webm":
            command += ["-c:v", "libvpx-vp9"]
        else:
            command += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
        subprocess.run([*command, str(path)], check=True, timeout=30)

    def download(self, result, kind, directory):
        entry = result["result"]["files"][kind]
        path = directory / entry["name"]
        path.write_bytes(self.call("GET", entry["url"].removeprefix("/api"), params={"download": True}).content)
        return path

    def clip(self, project, title, start, end, *, comp=None, caption=None):
        payload = {"title": title, "start_ms": start, "end_ms": end}
        if comp:
            payload["composition"] = comp
        if caption:
            payload["tracks"] = {"original": [caption]}
        return self.call("POST", f"{project}/clips", json=payload).json()


def clip_flow(test, directory, env, stream):
    origin = test.origin
    source = directory / "source.mp4"
    camera = directory / "camera.mp4"
    silent = directory / "silent.webm"
    test.fixture(source, "testsrc2=s=640x360:r=30:d=18", audio=True)
    test.fixture(camera, "color=red:s=320x180:r=30:d=3", audio=True)
    test.fixture(silent, "color=blue:s=640x360:r=30:d=5")

    test.call("POST", "/projects", status=403, headers={"Origin": "https://other.example"}, json={"title": "No"})
    test.call("GET", "/health", status=400, headers={"Host": "other.example"})
    test.call("POST", "/projects", status=422, json={"title": "Invalid", "youtube_url": "https://www.youtube.com/playlist?list=x"})
    test.call("POST", "/projects", status=422, json={"title": "Live", "youtube_url": "https://www.youtube.com/live/abcdefghijk"})
    value = test.call("POST", "/projects", json={"title": "Uji Windows", "youtube_url": "https://m.youtube.com/shorts/M7lc1UVf-VE?t=12"}).json()
    project = f"/projects/{value['id']}"
    assert value["needs_source"]
    queued_import = test.call("POST", f"{project}/analysis", json={}, status=202).json()
    assert queued_import["kind"] == "youtube" and queued_import["status"] == "queued"
    assert test.call("POST", f"{project}/analysis", json={}).json()["id"] == queued_import["id"]
    invalid = test.call("PUT", f"{project}/media/source", params={"filename": "invalid.mp4"}, data=b"not a video", status=422)
    assert invalid.json()["detail"]
    uploaded = test.upload(project, source)
    assert test.call("GET", f"/jobs/{queued_import['id']}").json()["status"] == "cancelled"
    asset = uploaded["project"]["source"]
    assert uploaded["job"]["status"] == "queued"
    same = test.call("POST", f"{project}/analysis", json={}).json()
    assert same["id"] == uploaded["job"]["id"]
    ref_url = "https://youtu.be/M7lc1UVf-VE?list=unused"
    unpaired = test.call("POST", "/projects", json={"title": "Referensi lain", "youtube_url": ref_url}).json()
    assert unpaired["needs_source"] and not uploaded["project"]["youtube_source_reusable"]
    reuse = test.call("PUT", f"{project}/youtube-source", json={"asset_id": asset["id"], "reuse": True}).json()
    assert reuse["youtube_source_reusable"]
    paired = test.call("POST", "/projects", json={"title": "Pasangan kedua", "youtube_url": "https://youtu.be/M7lc1UVf-VE?list=unused"}).json()
    assert paired["source"]["id"] == asset["id"]
    assert test.call("GET", f"/projects/{unpaired['id']}").json()["needs_source"]
    replica = test.call("POST", "/projects", json={"title": "Lepas pasangan", "youtube_url": ref_url}).json()
    detach = test.call("DELETE", f"/projects/{replica['id']}/media/source", params={"asset_id": asset["id"]}).json()
    assert detach["needs_source"] and not detach["youtube_source_reusable"]
    assert test.call("POST", "/projects", json={"title": "Setelah dilepas", "youtube_url": ref_url}).json()["needs_source"]
    assert test.call("GET", project).json()["source"]["id"] == asset["id"]
    assert test.call("POST", f"/projects/{paired['id']}/analysis", json={}).json()["status"] == "queued"
    response = test.call("GET", asset["url"].removeprefix("/api"), headers={"Range": "bytes=0-63"}, status=206)
    assert len(response.content) == 64 and response.headers["content-range"].startswith("bytes 0-63/")
    assert test.call("HEAD", asset["url"].removeprefix("/api")).headers["accept-ranges"] == "bytes"

    test.upload(project, camera, "camera")
    first = test.clip(project, "Klip satu", 1000, 5050, comp={"mode": "split", "offset_ms": 2200, "audio": "camera"},
                      caption={"start_ms": 950, "end_ms": 2400, "text": "Caption pertama, Indonesia."})
    second = test.clip(project, "Klip dua", 6000, 9000, comp={"mode": "pip", "offset_ms": 6600, "audio": "none"},
                       caption={"start_ms": 6800, "end_ms": 8500, "text": "Caption kedua."})
    body = {key: value for key, value in first.items() if key not in {"id", "position"}}
    body["title"] = "Split aman"
    path = f"{project}/clips/{first['id']}"
    assert test.call("PUT", path, json=body).json()["revision"] == 1
    test.call("PUT", path, json=body, status=409)
    test.call("PUT", f"{project}/clip-order", json={"clip_ids": [second["id"], first["id"]]})
    path_render = f"{project}/renders"
    preview_spec = {"clip_ids": [first["id"]], "srt": False}
    preview = test.call("POST", f"{path_render}/preview", json=preview_spec).json()
    export_spec = {"clip_ids": [second["id"], first["id"]], "resolution": 720}
    cancelled = test.call("POST", f"{path_render}/export", json=export_spec).json()
    test.call("POST", f"/jobs/{cancelled['id']}/cancel")
    test.job(cancelled, "cancelled")
    export = test.call("POST", f"/jobs/{cancelled['id']}/retry").json()
    assert cancelled["id"] != export["id"]

    silent_project = test.call("POST", "/projects", json={"title": "Tanpa audio"}).json()
    silent_path = f"/projects/{silent_project['id']}"
    test.upload(silent_path, silent)
    silent_analysis = test.call("POST", f"{silent_path}/analysis", json={}).json()
    silent_clip = test.clip(silent_path, "Tanpa suara", 250, 2250, comp={"mode": "fit"})
    silent_export = test.call("POST", f"{silent_path}/renders/export", json={"clip_ids": [silent_clip["id"]], "srt": False}).json()

    started = time.monotonic()
    with process(["-m", "backend.worker", "--supervised"], env, stream):
        preview = test.job(preview)
        preview_mp4 = test.download(preview, "mp4", directory)
        assert probe(test.settings, preview_mp4)["width"] == 540
        for offset, visible in (("0.4", False), ("1.5", True)):
            pixel = subprocess.check_output([test.settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-ss", offset,
                "-i", str(preview_mp4), "-vf", "crop=2:2:12:12", "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"])
            assert (pixel[0] > 170 and pixel[1] < 50 and pixel[2] < 50) if visible else max(pixel) < 30, pixel
        assert test.call("POST", f"{path_render}/preview", json=preview_spec).json()["id"] == preview["id"]
        result = test.job(export)
        mp4 = test.download(result, "mp4", directory)
        srt = test.download(result, "srt", directory).read_text(encoding="utf-8")
        info = probe(test.settings, mp4)
        assert (info["width"], info["height"], info["codec"], info["audio_codec"], info["fps"]) == (720, 1280, "h264", "aac", 30)
        assert abs(info["duration_ms"] - 7050) <= 20, info
        assert "00:00:00,800 --> 00:00:02,500\nCaption kedua." in srt, srt
        assert "00:00:03,000 --> 00:00:04,400\nCaption pertama" in srt, srt
        assert "tidak memiliki trek audio" in test.job(silent_analysis)["result"]["message"]
        silent_output = test.download(test.job(silent_export), "mp4", directory)
        silent_info = probe(test.settings, silent_output)
        assert silent_info["audio_stream"] is None and silent_info["width"] == 1080
        assert test.call("GET", silent_path).json()["source"]["url"]
        print(f"FFmpeg preview + 2 exports + proxy: {time.monotonic() - started:.2f}s | results: {mp4.name}, {silent_output.name}", flush=True)

        final_frame = test.clip(silent_path, "Frame akhir", 4999, 5000)
        tiny = test.call("POST", f"{silent_path}/renders/preview", json={"clip_ids": [final_frame["id"]]}).json()
        assert 30 <= test.job(tiny)["result"]["media"]["duration_ms"] <= 34

        long_clip = test.clip(project, "Tes batal berjalan", 0, 18000, comp={"mode": "split"})
        long_spec = {"clip_ids": [long_clip["id"]], "resolution": 1080}
        working = test.call("POST", f"{path_render}/export", json=long_spec).json()
        wait_for(lambda: test.call("GET", f"/jobs/{working['id']}").json()["status"] == "running", timeout=15)
        test.call("POST", f"/jobs/{working['id']}/cancel")
        assert test.job(working, "cancelled")["result"] is None
        assert test.call("DELETE", "/storage/cache").json()["removed"] == 2
        test.call("GET", preview["result"]["files"]["mp4"]["url"].removeprefix("/api"), status=404)
        assert test.call("GET", result["result"]["files"]["mp4"]["url"].removeprefix("/api")).ok

    failed = test.call("POST", f"{path_render}/export", json=export_spec).json()

    with sqlite3.connect(test.settings.database) as conn:
        relative = conn.execute("SELECT path FROM assets WHERE id=?", (asset["id"],)).fetchone()[0]
    path = test.settings.path(relative)
    moved = path.with_suffix(".missing")
    path.rename(moved)
    try:
        assert test.call("GET", project).json()["needs_source"]
        replacement = test.call("POST", f"{project}/analysis", json={}, status=202).json()
        assert replacement["kind"] == "youtube"
        test.call("POST", f"/jobs/{replacement['id']}/cancel", status=202)
        with process(["-m", "backend.worker", "--supervised"], env, stream):
            failure = test.job(failed, "failed")
            assert "File sumber hilang" in failure["error"] and failure["result"] is None
    finally:
        moved.rename(path)
    with process(["-m", "backend.worker", "--supervised"], env, stream):
        retry = test.call("POST", f"/jobs/{failed['id']}/retry").json()
        assert retry["id"] != failed["id"] and test.job(retry)["result"]["files"]["mp4"]
    assert test.call("GET", project).json()["clips"][0]["id"] == second["id"]
    assert test.call("GET", f"/jobs/{export['id']}").json()["result"]["files"]["mp4"]
    print(f"HTTP flow passed at {origin}", flush=True)
    return project, export["id"]


def aspect_flow(test, directory, env, stream):
    source = directory / "two-areas.mp4"
    test.fixture(source, "color=blue:s=640x360:r=30:d=2,drawbox=x=0:y=0:w=iw/2:h=ih:color=red:t=fill")
    value = test.call("POST", "/projects", json={"title": "Uji rasio"}).json()
    project = f"/projects/{value['id']}"
    test.upload(project, source)
    square = test.clip(project, "Split persegi", 0, 1000, comp={
        "aspect_ratio": "1:1", "mode": "split", "split": 0.42,
        "camera": {"w": 0.5}, "main": {"x": 0.5, "w": 0.5},
    })
    landscape = test.clip(project, "PiP horizontal", 0, 1000, comp={"aspect_ratio": "16:9", "mode": "pip", "pip_y": 0.65})
    portrait = test.clip(project, "Potret", 0, 1000, comp={"aspect_ratio": "4:5", "mode": "fit"})
    legacy = test.clip(project, "Klip lama", 0, 1000)
    with sqlite3.connect(test.settings.database) as conn:
        conn.execute("UPDATE clips SET content=json_remove(content, '$.composition.aspect_ratio') WHERE id=?", (legacy["id"],))
    snapshot = test.call("GET", project).json()
    assert snapshot["clips"][-1]["composition"]["aspect_ratio"] == "9:16"
    test.call("POST", f"{project}/clips", status=422, json={"title": "PiP di luar", "start_ms": 0, "end_ms": 1000,
              "composition": {"aspect_ratio": "16:9", "mode": "pip", "pip_y": 0.9}})

    def render(kind, ids, **options):
        job = test.call("POST", f"{project}/renders/{kind}", json={"clip_ids": ids, "resolution": 720, "srt": False, **options}).json()
        return test.job(job)

    def size(job):
        media = job["result"]["media"]
        return media["width"], media["height"]

    with process(["-m", "backend.worker", "--supervised"], env, stream):
        preview = render("preview", [square["id"]])
        assert size(preview) == (540, 540)
        assert size(render("preview", [portrait["id"]])) == (536, 670)
        assert size(render("preview", [legacy["id"]])) == (540, 960)
        assert size(render("export", [landscape["id"]])) == (1280, 720)
        result = render("export", [square["id"], landscape["id"]], aspect_ratio="4:5")
        assert size(result) == (720, 900)
        for job in (preview, result):
            path = test.download(job, "mp4", directory)
            width, height = size(job)
            for y, expected_channel in ((height // 5, 0), (height * 3 // 4, 2)):
                pixel = subprocess.check_output([test.settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-i", str(path),
                    "-vf", f"crop=2:2:{width // 2}:{y}", "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"])
                assert pixel[expected_channel] > 170 and pixel[2 - expected_channel] < 50, pixel
    print("Rasio preview dan ekspor lolos. Split dari satu file menghasilkan dua area berbeda.", flush=True)


def file_management_flow(test, directory, env, stream):
    value = test.call("POST", "/projects", json={"title": "Uji ganti sumber"}).json()
    project = f"/projects/{value['id']}"
    first = test.upload(project, directory / "two-areas.mp4")["project"]["source"]
    cue = {"start_ms": 0, "end_ms": 500, "text": "Caption file pertama."}
    clip = test.clip(project, "Klip file pertama", 0, 1000, caption=cue)
    export = test.call("POST", f"{project}/renders/export", json={"clip_ids": [clip['id']], "resolution": 720}).json()
    analysis_job = test.call("POST", f"{project}/analysis", json={}).json()
    test.call("PUT", f"{project}/media/source", params={"filename": "broken.mp4", "previous_asset_id": first["id"]},
              data=b"not an mp4", status=422)
    assert test.call("GET", project).json()["source"]["id"] == first["id"]
    assert test.call("GET", f"/jobs/{analysis_job['id']}").json()["status"] == "queued"

    changed = test.upload(project, directory / "camera.mp4", previous_asset_id=first["id"])["project"]
    second = changed["source"]
    assert second["id"] != first["id"] and not changed["clips"]
    assert [asset["id"] for asset in changed["archived_sources"]] == [first["id"]]
    assert test.call("GET", f"/jobs/{analysis_job['id']}").json()["status"] == "cancelled"
    assert test.call("GET", f"/jobs/{export['id']}").json()["status"] == "queued"
    test.call("PUT", f"{project}/clip-order", json={"clip_ids": [clip["id"]]}, status=409)
    test.call("DELETE", f"{project}/clips/{clip['id']}", status=404)
    test.call("DELETE", f"{project}/media/source", params={"asset_id": first["id"]}, status=409)
    second_clip = test.clip(project, "Klip file kedua", 0, 1000)

    cleared = test.call("DELETE", f"{project}/media/source", params={"asset_id": second["id"]}).json()
    assert cleared["needs_source"] and not cleared["clips"]
    assert {asset["id"] for asset in cleared["archived_sources"]} == {first["id"], second["id"]}
    with process(["-m", "backend.worker", "--supervised"], env, stream):
        output = test.download(test.job(export), "mp4", directory)
        assert probe(test.settings, output)["duration_ms"] == 1000

    restore = f"{project}/media/source/restore"
    restored = test.call("PUT", restore, json={"asset_id": first["id"], "previous_asset_id": None}).json()
    assert restored["clips"][0]["id"] == clip["id"] and restored["clips"][0]["tracks"]["original"] == [cue]
    restored = test.call("PUT", restore, json={"asset_id": second["id"], "previous_asset_id": first["id"]}).json()
    assert [item["id"] for item in restored["clips"]] == [second_clip["id"]]
    print("Ganti, hapus, dan pemulihan sumber lolos. Klip dan ekspor lama tetap tersedia.", flush=True)


def split_panel_flow(test, directory, env, stream):
    first = directory / "two-areas.mp4"
    second = directory / "split-bottom.mp4"
    test.fixture(second, "color=lime:s=320x180:r=30:d=1")
    project = f"/projects/{test.call('POST', '/projects', json={'title': 'Sumber Split'}).json()['id']}"
    main = test.upload(project, first)["project"]["source"]
    addition = test.upload(project, second, "split")
    asset_id = addition["asset_id"]
    assert addition["project"]["source"]["id"] == main["id"]
    assert [asset["id"] for asset in addition["project"]["split_assets"]] == [asset_id]
    comp = {"mode": "split", "split_top": {"source": "project", "zoom": 2, "focus_x": 0},
            "split_bottom": {"source": asset_id, "offset_ms": 250}}
    clip = test.clip(project, "Dua sumber", 500, 2000, comp=comp)
    other = f"/projects/{test.call('POST', '/projects', json={'title': 'Proyek lain'}).json()['id']}"
    test.upload(other, first)
    foreign = test.clip(other, "File dari proyek lain", 500, 2000, comp=comp)
    test.call("POST", f"{other}/renders/preview", json={"clip_ids": [foreign["id"]]}, status=409)

    def pixel(path, moment, x, y):
        return subprocess.check_output([test.settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-ss", moment,
            "-i", str(path), "-vf", f"crop=2:2:{x}:{y}", "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"])[:3]

    with process(["-m", "backend.worker", "--supervised"], env, stream):
        for kind in ("preview", "export"):
            job = test.call("POST", f"{project}/renders/{kind}", json={"clip_ids": [clip["id"]], "resolution": 720}).json()
            result = test.job(job)
            path = test.download(result, "mp4", directory)
            width, height = result["result"]["media"]["width"], result["result"]["media"]["height"]
            x, upper, lower = width // 2, height // 5, height * 3 // 4
            assert pixel(path, "0.5", x, upper)[0] > 170
            assert max(pixel(path, "0.1", x, lower)) < 30
            assert pixel(path, "0.5", x, lower)[1] > 170
            assert max(pixel(path, "1.4", x, lower)) < 30
    print("Split dari dua video dengan fokus dan offset independen lolos preview dan ekspor.", flush=True)


def speaker_flow(test, directory, env, stream):
    source = directory / "speakers.mp4"
    test.fixture(source,
                 "color=0xbc3030:s=640x360:r=30:d=6,drawbox=x=320:y=0:w=320:h=360:c=0x12a843:t=fill,"
                 "drawbox=x=150:y=165:w=60:h=26:c=white:t=fill:enable='lt(t,2.5)*lt(mod(t,0.25),0.125)',"
                 "drawbox=x=430:y=165:w=60:h=26:c=white:t=fill:enable='gte(t,3)*lt(t,5.5)*lt(mod(t,0.25),0.125)'",
                 audio=True)
    project = f"/projects/{test.call('POST', '/projects', json={'title': 'Sorotan podcast'}).json()['id']}"
    test.upload(project, source)
    clip = test.call("POST", f"{project}/clips", json={
        "title": "Podcast", "start_ms": 500, "end_ms": 5500,
        "composition": {"mode": "fit", "fit_backdrop": True},
        "speaker": {"people": [{"x": 180 / 640, "y": 178 / 360}, {"x": 460 / 640, "y": 178 / 360}]},
        "watermark": {"text": "@AkunUji", "position": "top-right"},
    }).json()
    with process(["-m", "backend.worker", "--supervised"], env, stream):
        job = test.call("POST", f"{project}/clips/{clip['id']}/speakers", status=202).json()
        assert job["clip_id"] == clip["id"]
        test.job(job)
        saved = test.call("GET", project).json()["clips"][0]
        cuts = saved["speaker"]["cuts"]
        turns = [cut for cut in cuts if cut["person"] is not None]
        assert [cut["person"] for cut in turns] == [0, 1], cuts
        assert turns[0]["at_ms"] >= 500 and 2700 <= turns[-1]["at_ms"] <= 3600, cuts
        assert cuts[-1]["person"] is None, cuts
        for kind in ("preview", "export"):
            request = test.call("POST", f"{project}/renders/{kind}", json={
                "clip_ids": [clip["id"]], "resolution": 720, "burn": False, "srt": False,
            }).json()
            path = test.download(test.job(request), "mp4", directory)
            width, height = (540, 960) if kind == "preview" else (720, 1280)
            first = render_frame(test, path, "1.00")
            second = render_frame(test, path, "3.35")

            def pixel(frame, x, y):
                index = (round(y * height) * width + round(x * width)) * 3
                return frame[index:index + 3]

            left = pixel(first, .21, .69)
            right = pixel(second, .79, .69)
            corner = pixel(first, .055, .775)
            assert left[0] > 150 and left[1] < 90, left
            assert right[1] > 130 and right[0] < 90, right
            assert max(corner) < 130, corner
            watermark = max(pixel(first, x / width, y / height)[0]
                            for y in range(round(height * .035), round(height * .08))
                            for x in range(round(width * .65), round(width * .97)))
            assert watermark > 180, watermark
        edit = {key: value for key, value in saved.items() if key not in {"id", "position"}}
        left = {"x": 180 / 640, "y": 178 / 360}
        right = {"x": 460 / 640, "y": 178 / 360}
        edit["speaker"]["locked_person"] = 0
        edit["speaker"]["bubble"] = {"size": .16, "x": .72, "y": .12}
        edit["speaker"]["people"][0]["tracking"] = [
            {"at_ms": 500, "point": left}, {"at_ms": 2300, "point": left},
            {"at_ms": 3100, "point": right}, {"at_ms": 3800, "point": right}, {"at_ms": 4700, "point": None},
        ]
        test.call("PUT", f"{project}/clips/{clip['id']}", json=edit)
        request = test.call("POST", f"{project}/renders/export", json={
            "clip_ids": [clip["id"]], "resolution": 720, "burn": False, "srt": False,
        }).json()
        path = test.download(test.job(request), "mp4", directory)
        width, height = 720, 1280
        x, y = .72 * (width - 116) + 58, .12 * (height - 116) + 58
        first, following, hidden = [pixel(render_frame(test, path, at), x / width, y / height)
                                    for at in ("1.00", "3.00", "4.60")]
        assert first[0] > 150 and first[1] < 90, first
        assert following[1] > 130 and following[0] < 90, following
        assert max(hidden) < 130, hidden
    print("Sorotan otomatis, kunci orang, gerak crop, ukuran, posisi, dan watermark lolos render.", flush=True)


def caption_placement_flow(test, directory, env, stream):
    path = directory / "caption-black.mp4"
    test.fixture(path, "color=black:s=640x360:r=30:d=2")
    project = f"/projects/{test.call('POST', '/projects', json={'title': 'Posisi caption'}).json()['id']}"
    test.upload(project, path)
    body = {
        "title": "Caption bebas", "start_ms": 0, "end_ms": 2000,
        "style": {"size": 70, "bold": True, "placement": {"x": .32, "y": .38}},
        "tracks": {"original": [{"start_ms": 200, "end_ms": 1700, "text": "Caption pindah"}]},
    }
    clip = test.call("POST", f"{project}/clips", json=body).json()
    assert test.call("GET", project).json()["clips"][0]["style"]["placement"] == body["style"]["placement"]
    with process(["-m", "backend.worker", "--supervised"], env, stream):
        for kind, width, height in (("preview", 540, 960), ("export", 1280, 720)):
            job = test.call("POST", f"{project}/renders/{kind}", json={
                "clip_ids": [clip["id"]], "resolution": 720, "aspect_ratio": "16:9", "burn": True, "srt": True,
            }).json()
            result = test.job(job)
            video = test.download(result, "mp4", directory)
            frame = render_frame(test, video, "0.75")
            lit = [index for index, value in enumerate(frame[::3]) if value > 180]
            assert lit and len(frame) == width * height * 3
            left, right = min(index % width for index in lit), max(index % width for index in lit)
            assert abs((left + right) / 2 / width - .32) < .03, (left, right)
            assert abs((lit[0] // width + lit[-1] // width) / 2 / height - .38) < .03
            if kind == "export":
                srt = test.download(result, "srt", directory).read_text(encoding="utf-8")
                assert srt == "1\n00:00:00,200 --> 00:00:01,700\nCaption pindah\n\n"
    print("Posisi caption bebas lolos preview vertikal, ekspor horizontal, dan SRT.", flush=True)


def ranking_flow(test, directory, env, stream):
    source = directory / "ranking-black.mp4"
    test.fixture(source, "color=black:s=640x360:r=30:d=4")
    project = f"/projects/{test.call('POST', '/projects', json={'title': 'Ranking uji'}).json()['id']}"
    test.upload(project, source)
    first = test.call("POST", f"{project}/clips", json={
        "title": "Klip pertama", "start_ms": 0, "end_ms": 1500,
        "ranking": {"title": "Judul sendiri", "rank": 4, "label": "Momen khusus"},
        "composition": {"mode": "fit", "fit_backdrop": True},
        "tracks": {"original": [{"start_ms": 150, "end_ms": 1300, "text": "satu dua"}]},
    }).json()
    second = test.clip(project, "Klip kedua", 2000, 3500,
                       caption={"start_ms": 2050, "end_ms": 3450, "text": "awal akhirnya"})
    test.call("POST", f"{project}/renders/export", status=422, json={
        "clip_ids": [str(index) for index in range(6)], "ranking": {"title": "Terlalu banyak"},
    })
    with process(["-m", "backend.worker", "--supervised"], env, stream):
        job = test.call("POST", f"{project}/renders/export", json={
            "clip_ids": [second["id"], first["id"]], "resolution": 720, "aspect_ratio": "16:9",
            "ranking": {"title": "TOP 5 MOMEN UJI"},
        }).json()
        result = test.job(job)
        video = test.download(result, "mp4", directory)
        info = probe(test.settings, video)
        width, height = info["width"], info["height"]
        assert (width, height, info["duration_ms"]) == (720, 1280, 3000)

        def region(frame, x1, x2, y1, y2):
            start, end = round(x1 * width) * 3, round(x2 * width) * 3
            return b"".join(frame[y * width * 3 + start:y * width * 3 + end]
                            for y in range(round(y1 * height), round(y2 * height)))

        def white(frame, y):
            area = region(frame, .169, .85, y - .025, y + .025)
            return sum(min(area[i:i+3]) > 205 for i in range(0, len(area), 3))

        a = render_frame(test, video, "0.35")
        b = render_frame(test, video, "1.85")
        assert white(a, .245) > 70 and white(a, .349) < 5
        assert white(b, .245) < 5 and white(b, .349) > 70
        assert max(region(a, .05, .95, .055, .17)) > 200
        before = region(a, .3, .8, .7, .8)
        after = region(render_frame(test, video, "1.1"), .3, .8, .7, .8)
        assert max(before) > 200 and max(after) > 200 and before != after
    original = test.call("GET", project).json()["clips"][0]["ranking"]
    assert original == first["ranking"]
    print("Ranking bernomor mengikuti urutan ekspor dan caption berganti per kata.", flush=True)


def render_frame(test, path, time):
    return subprocess.check_output([test.settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-ss", time,
                                     "-i", str(path), "-frames:v", "1", "-pix_fmt", "rgb24",
                                     "-c:v", "rawvideo", "-threads:v", "1", "-f", "rawvideo", "-"], timeout=20)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep", type=Path, help="Use an empty directory and keep the fixtures/results.")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as transient:
        directory = args.keep.resolve() if args.keep else Path(transient)
        directory.mkdir(parents=True, exist_ok=True)
        assert not any(directory.iterdir()), directory
        with socket.socket() as temporary:
            temporary.bind(("127.0.0.1", 0))
            port = temporary.getsockname()[1]
        origin = f"http://127.0.0.1:{port}"
        env = {**os.environ, "CLIPPER_DATA": str(directory / "data"), "CLIPPER_ORIGINS": origin,
               "CLIPPER_MODELS": str(directory / "models-empty"), "PYTHONUTF8": "1"}
        os.environ["CLIPPER_DATA"] = env["CLIPPER_DATA"]
        test = Harness(origin, Settings.load())
        server_args = ["-m", "uvicorn", "backend.api:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"]
        log = directory / "test.log"
        try:
            with log.open("wb") as stream:
                with process(server_args, env, stream):
                    wait_for(lambda: test.call("GET", "/health"), timeout=20)
                    project, export = clip_flow(test, directory, env, stream)
                    aspect_flow(test, directory, env, stream)
                    file_management_flow(test, directory, env, stream)
                    split_panel_flow(test, directory, env, stream)
                    speaker_flow(test, directory, env, stream)
                    caption_placement_flow(test, directory, env, stream)
                    ranking_flow(test, directory, env, stream)
                with process(server_args, env, stream):
                    wait_for(lambda: test.call("GET", "/health"), timeout=20)
                    assert test.call("GET", project).json()["clips"]
                    assert test.call("GET", f"/jobs/{export}").json()["status"] == "succeeded"
                print("Project and render history persisted after API restart.")
        except BaseException:
            print(log.read_text(encoding="utf-8", errors="replace"), file=sys.stderr)
            raise


if __name__ == "__main__":
    main()
