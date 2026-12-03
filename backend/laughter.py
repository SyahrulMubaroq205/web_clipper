from itertools import chain

from .models import require_model


RATE = 16_000
HOP = 7680
WINDOW = 15_600
SCAN_VERSION = 2


def scan_laughter(settings, asset, chunks):
    import numpy as np
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = min(settings.threads, 4)
    options.inter_op_num_threads = 1
    model = require_model(settings, "laughter") / "yamnet.onnx"
    session = ort.InferenceSession(str(model), sess_options=options, providers=["CPUExecutionProvider"])
    model_input = session.get_inputs()[0].name
    model_output = session.get_outputs()[0].name
    duration = asset["info"]["duration_ms"]
    chunk = next(chunks, None)
    start = 0
    frames = []
    if chunk is None:
        return []

    for following in chain(chunks, (None,)):
        tail = following[:WINDOW] if following is not None else np.empty(0, dtype=np.int16)
        waveform = np.concatenate((chunk, tail)).astype(np.float32)
        waveform /= 32768.0
        scores, = session.run([model_output], {model_input: waveform})
        # Include the laughter class and its AudioSet subtypes.
        count = (len(chunk) + HOP - 1) // HOP
        for index, strength in enumerate(scores[:count, 13:19].max(axis=1)):
            time = (start + index * HOP) * 1000 // RATE
            if time < duration and strength >= .17:
                frames.append((time, float(strength)))
        start += len(chunk)
        print(f"out_time_us={min(duration, start * 1000 // RATE) * 1000}", flush=True)
        chunk = following
        if start * 1000 // RATE >= duration:
            break
    return laughter_events(frames, duration)


def laughter_events(frames, duration):
    bursts = []
    for time, score in frames:
        if not bursts or time - bursts[-1][-1][0] > 1480:
            bursts.append([])
        bursts[-1].append((time, score))

    reactions = []
    for burst in bursts:
        peak = max(score for _, score in burst)
        if peak < .48 and (peak < .26 or sum(score >= .20 for _, score in burst) < 3):
            continue
        start, peak_time = burst[0][0], max(burst, key=lambda entry: entry[1])[0]
        # Long applause or laughter can span several topics. Keep the setup near its loudest reaction.
        left = max(start, peak_time - 6000)
        right = min(duration, burst[-1][0] + 975, peak_time + 7200)
        nearby = [score for time, score in burst if left <= time < right]
        evidence = sum(nearby)
        if left < right:
            reactions.append({
                "start_ms": left, "end_ms": right, "peak_ms": peak_time, "peak_score": peak,
                "sustained_ms": 480 * sum(score >= .20 for score in nearby),
                "score": peak * 2 + min(4.0, evidence) * .25,
            })
    return reactions
