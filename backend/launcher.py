import subprocess
import sys
import threading

import uvicorn

from .config import ROOT


def main():
    worker = subprocess.Popen([sys.executable, "-m", "backend.worker", "--supervised"], cwd=ROOT, stdin=subprocess.PIPE)
    server = uvicorn.Server(uvicorn.Config("backend.api:app", host="127.0.0.1", port=8000, proxy_headers=False))

    def watch_worker():
        worker.wait()
        if not server.should_exit:
            print("Worker berhenti. Periksa log lalu jalankan kembali Clipper.", file=sys.stderr, flush=True)
            server.should_exit = True

    watcher = threading.Thread(target=watch_worker)
    watcher.start()
    try:
        server.run()
    except KeyboardInterrupt:
        pass
    finally:
        server.should_exit = True
        if worker.stdin:
            worker.stdin.close()
        try:
            worker.wait(timeout=8)
        except subprocess.TimeoutExpired:
            worker.kill()
            worker.wait()
        watcher.join()
    if worker.returncode not in (0, None):
        sys.exit(1)


if __name__ == "__main__":
    main()

