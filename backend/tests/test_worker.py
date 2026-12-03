import os
import tempfile
import unittest
from pathlib import Path

from .smoke import process, wait_for


class WorkerShutdownTests(unittest.TestCase):
    def test_duplicate_exits_with_control_pipe_open(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            env = {**os.environ, "CLIPPER_DATA": str(data), "PYTHONUTF8": "1"}
            args = ["-m", "backend.worker", "--supervised"]
            owner_log = data / "owner.log"
            duplicate_log = data / "duplicate.log"
            with owner_log.open("wb") as owner_output, duplicate_log.open("wb") as duplicate_output:
                with process(args, env, owner_output) as owner:
                    wait_for(lambda: "Worker siap" in owner_log.read_text(encoding="utf-8"), timeout=15)
                    with process(args, env, duplicate_output) as duplicate:
                        self.assertEqual(duplicate.wait(timeout=10), 1)
                    self.assertIsNone(owner.poll())
                self.assertEqual(owner.returncode, 0)
            self.assertIn("Worker lain sudah berjalan", duplicate_log.read_text(encoding="utf-8"))
