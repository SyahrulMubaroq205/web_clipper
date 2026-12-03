import io
import tempfile
import unittest
import wave
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from backend.inference import transcribe


class InferenceTests(unittest.TestCase):
    def test_small_bounds_decoder_memory_and_retains_word_timestamps(self):
        import numpy as np

        model = Mock()
        model.feature_extractor.sampling_rate = 16_000
        model.transcribe.return_value = ([], SimpleNamespace(language="id"))
        creator = Mock(return_value=model)
        settings = SimpleNamespace(path=lambda name: name, threads=4)
        payload = {"model": "small", "language": "id", "asset": {"path": "clip.wav", "info": {"duration_ms": 1000}}}

        with patch.dict("sys.modules", {"faster_whisper": SimpleNamespace(WhisperModel=creator)}), \
                patch("backend.inference.require_model", return_value="small"), \
                patch("backend.inference.audio_chunks", return_value=iter([np.zeros(16_000, dtype=np.int16)])), \
                redirect_stdout(io.StringIO()):
            transcribe(settings, payload)

        self.assertEqual(creator.call_args.kwargs["cpu_threads"], 2)
        self.assertEqual(model.transcribe.call_args.kwargs["beam_size"], 2)
        self.assertTrue(model.transcribe.call_args.kwargs["word_timestamps"])

    def test_long_audio_uses_bounded_windows_and_keeps_source_timestamps(self):
        rate = 16_000
        duration = 125_000
        first = SimpleNamespace(start=59.5, end=60.5, text="sebelum sesudah", words=[
            SimpleNamespace(start=59.5, end=60, word=" sebelum"),
            SimpleNamespace(start=60, end=60.5, word=" sesudah"),
        ])
        repeated = SimpleNamespace(start=1.5, end=2.5, text=first.text, words=[
            SimpleNamespace(start=1.5, end=2, word=" sebelum"),
            SimpleNamespace(start=2, end=2.5, word=" sesudah"),
        ])
        final = SimpleNamespace(start=5, end=6, text="akhir", words=[])
        info = SimpleNamespace(language="id")
        model = Mock()
        model.feature_extractor.sampling_rate = rate
        model.transcribe.side_effect = [([first], info), ([repeated], info), ([final], info)]

        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "audio.wav"
            with wave.open(str(source), "wb") as audio:
                audio.setparams((1, 2, rate, 0, "NONE", "not compressed"))
                second = b"\0\0" * rate
                for _ in range(duration // 1000):
                    audio.writeframes(second)
            settings = SimpleNamespace(path=lambda _: source, threads=1)
            payload = {"model": "base", "language": "auto", "asset": {"path": "audio.wav", "info": {"duration_ms": duration}}}
            progress = io.StringIO()
            with patch.dict("sys.modules", {"faster_whisper": SimpleNamespace(WhisperModel=Mock(return_value=model))}), \
                    patch("backend.inference.require_model", return_value=directory), redirect_stdout(progress):
                result = transcribe(settings, payload)

        calls = model.transcribe.call_args_list
        self.assertEqual([len(call.args[0]) // rate for call in calls], [62, 64, 7])
        self.assertEqual([call.kwargs["language"] for call in calls], [None, "id", "id"])
        self.assertEqual(result["language"], "id")
        self.assertEqual([(item["start_ms"], item["end_ms"], item["text"]) for item in result["segments"]], [
            (59_500, 60_000, "sebelum"), (60_000, 60_500, "sesudah"), (123_000, 124_000, "akhir"),
        ])
        self.assertEqual(progress.getvalue().splitlines(), [
            "out_time_us=60000000", "out_time_us=120000000", "out_time_us=125000000",
        ])
