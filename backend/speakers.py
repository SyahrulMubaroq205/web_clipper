import math

from .media import MediaError, ffmpeg_base, media_input, even, require_space, seconds


SAMPLE_FPS = 8
SAMPLE_MS = 1000 // SAMPLE_FPS
AUDIO_RATE = 8000
MAX_AUTO_MS = 180_000


def sample_frames(path, width, height, people, size, start):
    import numpy as np

    side = min(width, height) * size

    def region(x, y):
        return (slice(max(0, round(y - side * .10)), min(height, round(y + side * .10)) + 1),
                slice(max(0, round(x - side * .18)), min(width, round(x + side * .18)) + 1))

    mouths = [region(point.x * (width - 1), point.y * (height - 1)) for point in people]
    upper = [region(point.x * (width - 1), max(0, point.y * (height - 1) - side * .28)) for point in people]
    pixels = width * height
    sample = (slice(None, None, max(1, height // 24)), slice(None, None, max(1, width // 32)))

    def read_frame(stream):
        raw = stream.read(pixels)
        if len(raw) == pixels:
            return np.frombuffer(raw, dtype=np.uint8).reshape(height, width).astype(np.int16)
        return None

    previous = None
    with path.open("rb") as stream:
        references = {}
        for index, point in enumerate(people):
            if point.frame_ms is not None and point.frame_ms >= start:
                stream.seek(((point.frame_ms - start) // SAMPLE_MS) * pixels)
                frame = read_frame(stream)
                if frame is not None:
                    references[index] = frame[sample].copy()
        stream.seek(0)
        while (frame := read_frame(stream)) is not None:
            if previous is None:
                yield [0.0] * len(people)
            else:
                difference = np.abs(frame - previous)
                scene_motion = difference.mean()
                if scene_motion > 25:
                    yield [0.0] * len(people)
                else:
                    scores = [max(0.0, difference[mouth].mean() - .70 * difference[face].mean() - scene_motion * .75)
                              for mouth, face in zip(mouths, upper)]
                    for index, reference in references.items():
                        if scores[index] and np.abs(frame[sample] - reference).mean() > 26:
                            scores[index] = 0.0
                    yield scores
            previous = frame


def audio_activity(path, frames):
    import wave
    import numpy as np

    count = AUDIO_RATE // SAMPLE_FPS
    with wave.open(str(path), "rb") as audio:
        pcm = np.frombuffer(audio.readframes(frames * count), dtype="<i2")
    if len(pcm) < frames * count:
        pcm = np.pad(pcm, (0, frames * count - len(pcm)))
    windows = pcm.reshape(frames, count).astype(np.float32) / 32768
    volume = np.sqrt(np.mean(windows ** 2, axis=1))
    floor = max(.005, min(.018, float(np.quantile(volume, .2)) * 2))
    return volume > floor


def choose_speakers(scores, speaking, start):
    import numpy as np

    if len(scores) < 3:
        return []
    noise = np.quantile(scores, .4, axis=0)
    scores = np.maximum(0, scores - noise)
    nearby = np.pad(scores, ((1, 1), (0, 0)), mode="edge")
    smoothed = (nearby[:-2] + 2 * scores + nearby[2:]) / 4
    active, candidate = None, None
    held = 0
    cuts = []
    for index, (values, voiced) in enumerate(zip(smoothed, speaking)):
        winner = int(values.argmax())
        runner_up = float(np.partition(values, -2)[-2])
        proposed = None
        if voiced and values[winner] >= 1.5:
            if values[winner] >= 1.25 * runner_up + .4:
                proposed = winner
            elif active is not None and values[active] >= 1.0:
                proposed = active
        held = held + 1 if proposed == candidate else 1
        candidate = proposed
        if held == 3 and candidate != active:
            active = candidate
            cuts.append({"at_ms": start + (index - held + 1) * SAMPLE_MS, "person": active})
    return cuts


def prepare_speaker_samples(settings, context, folder, asset, clip, speech):
    start, end = clip["start_ms"], clip["end_ms"]
    path = settings.path(asset["path"])
    if not path.is_file():
        raise MediaError("File sumber hilang. Pasangkan kembali video.")
    info = asset["info"]
    aspect = info["width"] / info["height"]
    width, height = even(320 * min(1, aspect)), even(320 / max(1, aspect))
    frames = math.ceil((end - start) / SAMPLE_MS)
    require_space(settings.data, frames * (width * height + AUDIO_RATE // SAMPLE_FPS * 2))
    context.stage("Membaca gerak wajah dari klip", 0)
    command = ffmpeg_base(settings) + media_input(settings, path, start)
    command += ["-map", f"0:{info['video_stream']}", "-t", seconds(end - start), "-an",
                "-vf", f"fps={SAMPLE_FPS},scale={width}:{height},setsar=1,format=gray",
                "-c:v", "rawvideo", "-threads:v", "1", "-f", "rawvideo", "frames.gray"]
    if speech is None:
        command += ["-map", f"0:{info['audio_stream']}", "-t", seconds(end - start), "-vn",
                    "-ar", str(AUDIO_RATE), "-ac", "1", "-c:a", "pcm_s16le", "sound.wav"]
    context.run(command, folder, expected=(end - start) / 1000, progress=True)
    return {"width": width, "height": height, "frames": frames, "start_ms": start, "end_ms": end,
            "speaker": clip["speaker"], "speech": speech}


def read_speakers(folder, payload):
    from .schema import SpeakerStyle

    speaker = SpeakerStyle.model_validate(payload["speaker"])
    start, speech = payload["start_ms"], payload["speech"]
    person = payload.get("follow_person")
    if person is not None:
        from .face_motion import follow_location

        return follow_location(folder / "frames.gray", payload["width"], payload["height"],
                               start, payload["end_ms"], SAMPLE_MS, speaker.people[person], speaker.size)
    scores = list(sample_frames(folder / "frames.gray", payload["width"], payload["height"],
                                speaker.people, speaker.size, start))[:payload["frames"]]
    if len(scores) < 3:
        return []
    if speech is None:
        speaking = audio_activity(folder / "sound.wav", len(scores))
    else:
        speaking = [False] * len(scores)
        for left, right in speech:
            first = max(0, (left - start) // SAMPLE_MS)
            last = min(len(scores), math.ceil((right - start) / SAMPLE_MS))
            speaking[first:last] = [True] * max(0, last - first)
    cuts = choose_speakers(scores, speaking, start)
    if cuts and cuts[-1]["person"] is not None:
        cuts.append({"at_ms": payload["end_ms"], "person": None})
    return cuts
