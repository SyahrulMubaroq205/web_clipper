import tempfile
import unittest
from pathlib import Path

import numpy as np

from backend.face_motion import follow_location
from backend.schema import SpeakerPoint


class FaceMotionTests(unittest.TestCase):
    def test_follows_a_moving_target_and_stops_at_camera_cut(self):
        width, height = 100, 64
        start, sample_ms = 5000, 125
        frames = np.full((24, height, width), 35, dtype=np.uint8)
        texture = np.random.default_rng(4).integers(65, 230, (15, 15), dtype=np.uint8)
        for index in range(16):
            x = 24 + index
            frames[index, 20:35, x-7:x+8] = texture
        frames[16:20].fill(180)
        frames[16:20, 20:35, 21:36] = texture
        for index in range(20, 24):
            x = 26 + index - 20
            frames[index, 20:35, x-7:x+8] = texture
        person = SpeakerPoint(x=24 / (width - 1), y=32 / (height - 1), frame_ms=start)
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "frames.gray"
            frames.tofile(source)
            result = follow_location(source, width, height, start, 8000, sample_ms, person, .42)
        self.assertAlmostEqual(result[0]["point"]["x"], person.x)
        before_cut = [item for item in result if item["at_ms"] < 7000]
        self.assertGreater(before_cut[-1]["point"]["x"], person.x + .13)
        self.assertEqual([item for item in result if 7000 <= item["at_ms"] < 7500], [{"at_ms": 7000, "point": None}])
        self.assertAlmostEqual(next(item["point"]["x"] for item in result if item["at_ms"] == 7500), 26 / (width - 1))
        self.assertEqual(result[-1], {"at_ms": 8000, "point": None})
