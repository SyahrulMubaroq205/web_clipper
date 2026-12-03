import argparse
import json
import os
from itertools import chain
from pathlib import Path

from .config import Settings
from .models import MODELS, download, require_model


def audio_chunks(path, sample_rate):
    import av

    chunk_samples = 60 * sample_rate
    resampler = av.AudioResampler(format="s16", layout="mono", rate=sample_rate)
    fifo = av.AudioFifo()
    with av.open(str(path), mode="r", metadata_errors="ignore") as container:
        frames = container.decode(audio=0)
        for frame in chain(frames, (None,)):
            for converted in resampler.resample(frame):
                converted.pts = None
                fifo.write(converted)
                while fifo.samples >= chunk_samples:
                    yield fifo.read(chunk_samples).to_ndarray().reshape(-1)
    if fifo.samples:
        yield fifo.read().to_ndarray().reshape(-1)


def window_segments(segments, offset, start, end):
    for segment in segments:
        left = offset + round(segment.start * 1000)
        right = offset + round(segment.end * 1000)
        segment_start, segment_end = max(start, left), min(end, right)
        if segment_start >= segment_end or not (text := segment.text.strip()):
            continue
        words = []
        for word in segment.words or []:
            word_start = offset + round(word.start * 1000)
            word_end = offset + round(word.end * 1000)
            if not start <= (word_start + word_end) // 2 < end:
                continue
            word_start, word_end = max(segment_start, word_start), min(segment_end, word_end)
            if word_start < word_end:
                words.append({"start_ms": word_start, "end_ms": word_end, "text": word.word})
        if left < start or right > end:
            if words:
                text = "".join(word["text"] for word in words).strip()
                segment_start, segment_end = words[0]["start_ms"], words[-1]["end_ms"]
            elif segment.words or not start <= (left + right) // 2 < end:
                continue
        yield {"start_ms": segment_start, "end_ms": segment_end, "text": text, "words": words}


def transcribe(settings, payload):
    import numpy as np
    from faster_whisper import WhisperModel

    model_key = payload["model"]
    # Reduce decoder scratch space for Small on hosts with limited RAM.
    threads = min(settings.threads, 2) if model_key == "small" else settings.threads
    hypotheses = 2 if model_key == "small" else 5
    model = WhisperModel(str(require_model(settings, model_key)), device="cpu", compute_type="int8",
                         cpu_threads=threads, local_files_only=True)
    asset = payload["asset"]
    duration = asset["info"]["duration_ms"]
    language = None if payload["language"] == "auto" else payload["language"]
    rate = model.feature_extractor.sampling_rate
    # Include speech around each cut, but only save timestamps owned by the current chunk.
    overlap = 2 * rate
    chunks = audio_chunks(settings.path(asset["path"]), rate)
    previous = np.empty(0, dtype=np.int16)
    chunk = next(chunks, None)
    samples = 0
    result = []
    if chunk is None:
        return {"language": None, "segments": result}
    for following in chain(chunks, (None,)):
        start = round(samples * 1000 / rate)
        end = min(duration, round((samples + len(chunk)) * 1000 / rate))
        if start >= end:
            break
        tail = following[:overlap] if following is not None else np.empty(0, dtype=np.int16)
        audio = np.concatenate((previous, chunk, tail)).astype(np.float32)
        audio /= 32768.0
        offset = round((samples - len(previous)) * 1000 / rate)
        segments, info = model.transcribe(audio, language=language, task="transcribe",
                                          beam_size=hypotheses, best_of=hypotheses, word_timestamps=True, vad_filter=True,
                                          vad_parameters={"min_silence_duration_ms": 500})
        current = list(window_segments(segments, offset, start, end))
        result.extend(current)
        if current:
            language = info.language
        print(f"out_time_us={end * 1000}", flush=True)
        samples += len(chunk)
        previous, chunk = chunk[-overlap:], following
    return {"language": language if result else None, "segments": result}


def translate(settings, payload):
    import torch
    from transformers import MarianMTModel, MarianTokenizer

    torch.set_num_threads(settings.threads)
    directory = require_model(settings, f"{payload['source']}-{payload['target']}")
    tokenizer = MarianTokenizer.from_pretrained(str(directory), local_files_only=True)
    model = MarianMTModel.from_pretrained(str(directory), local_files_only=True).eval()
    values = payload["cues"]
    result = []
    with torch.inference_mode():
        for position in range(0, len(values), 8):
            batch = values[position:position + 8]
            encoded = tokenizer([cue["text"] for cue in batch], padding=True, truncation=True, return_tensors="pt")
            output = model.generate(**encoded, max_new_tokens=256)
            texts = tokenizer.batch_decode(output, skip_special_tokens=True)
            result.extend({**cue, "text": text.strip()[:1000] or cue["text"]} for cue, text in zip(batch, texts))
    return result


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    setup = commands.add_parser("download")
    setup.add_argument("models", nargs="+", choices=MODELS)
    for command in ("transcribe", "translate", "speakers", "laughter"):
        local = commands.add_parser(command)
        local.add_argument("input", type=Path)
        local.add_argument("output", type=Path)
    args = parser.parse_args()
    settings = Settings.load()
    settings.prepare()
    if args.command == "download":
        for key in args.models:
            print(f"Menyiapkan model {key}", flush=True)
            download(settings, key)
        return
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    payload = json.loads(args.input.read_text(encoding="utf-8"))
    if args.command == "speakers":
        from .speakers import read_speakers
        result = read_speakers(args.input.parent, payload)
    elif args.command == "laughter":
        from .laughter import RATE, scan_laughter
        asset = payload["asset"]
        result = scan_laughter(settings, asset, audio_chunks(settings.path(asset["path"]), RATE))
    else:
        operation = transcribe if args.command == "transcribe" else translate
        result = operation(settings, payload)
    args.output.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()

