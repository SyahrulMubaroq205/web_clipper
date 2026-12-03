def follow_location(path, width, height, start, end, sample_ms, person, size):
    import numpy as np

    frame_bytes = width * height
    count = min(path.stat().st_size // frame_bytes, (end - start + sample_ms - 1) // sample_ms)
    if count < 2:
        return []
    frames = np.memmap(path, dtype=np.uint8, mode="r", shape=(count, height, width))
    side = min(width, height) * size
    half = min(max(3, round(side * .23)), (min(width, height) - 1) // 2)
    if half < 2:
        return []
    search = min(16, max(4, round(side * .28)))
    scene = (slice(None, None, max(1, height // 24)), slice(None, None, max(1, width // 32)))
    marks = {person.frame_ms if person.frame_ms is not None else start: person}
    marks.update((item.at_ms, item.point) for item in person.adjustments)
    seeds = {min(count - 1, (time - start) // sample_ms): point for time, point in sorted(marks.items()) if start <= time < end}
    ordered = sorted(seeds)
    output = []

    for index, at in enumerate(ordered):
        point = seeds[at]
        mouth_x, mouth_y = point.x * (width - 1), point.y * (height - 1)
        x = max(half, min(width - half - 1, round(mouth_x)))
        y = max(half, min(height - half - 1, round(mouth_y - side * .21)))
        template = frames[at, y-half:y+half+1, x-half:x+half+1].astype(np.float32)
        template -= template.mean()
        power = (template ** 2).sum()
        if power < template.size * 25:
            continue
        first = (ordered[index - 1] + at) // 2 + 1 if index else 0
        last = (ordered[index + 1] + at) // 2 if index + 1 < len(ordered) else count - 1
        left = follow_direction(frames, range(at - 1, first - 1, -1), at, x, y, half, search, scene, template, power)
        right = follow_direction(frames, range(at + 1, last + 1), at, x, y, half, search, scene, template, power)
        if not left and not right:
            continue
        spans = []
        for item in [*reversed(left), (at, x, y), *right]:
            if not spans or item[0] != spans[-1][-1][0] + 1:
                spans.append([])
            spans[-1].append(item)
        for span in spans:
            if len(span) < 2:
                continue
            smooth_x, smooth_y = span[0][1:]
            for i, (frame, pos_x, pos_y) in enumerate(span):
                if frame == at:
                    smooth_x, smooth_y = x, y
                else:
                    smooth_x = .72 * pos_x + .28 * smooth_x
                    smooth_y = .72 * pos_y + .28 * smooth_y
                if i % 2 == 0 or frame == at or i == len(span) - 1:
                    output.append({"at_ms": start + frame * sample_ms, "point": {
                        "x": max(0, min(1, (smooth_x + mouth_x - x) / (width - 1))),
                        "y": max(0, min(1, (smooth_y + mouth_y - y) / (height - 1))),
                    }})
            output.append({"at_ms": min(end, start + (span[-1][0] + 1) * sample_ms), "point": None})

    # A second marked shot may start on the first frame after another tracked shot.
    return list({item["at_ms"]: item for item in output}.values())


def follow_direction(frames, indexes, seed, x, y, half, search, scene, template, power):
    import numpy as np

    _, height, width = frames.shape
    reference = frames[seed][scene].astype(np.int16)
    previous = reference
    anchor_x, anchor_y = x, y
    patch = 2 * half + 1
    found = []
    missed = 0
    lost = False
    step = indexes.step
    for index in indexes:
        frame = frames[index]
        small = frame[scene].astype(np.int16)
        cut = np.abs(small - previous).mean() > 21
        scene_error = np.abs(small - reference).mean()
        previous = small
        if cut or scene_error > 28:
            x, y = anchor_x, anchor_y
            lost, missed = True, 0
        if scene_error > (22 if lost else 28):
            continue
        left, right = max(half, x - search), min(width - half - 1, x + search)
        top, bottom = max(half, y - search), min(height - half - 1, y + search)
        region = frame[top-half:bottom+half+1, left-half:right+half+1]
        patches = np.lib.stride_tricks.sliding_window_view(region, (patch, patch)).astype(np.float32)
        patches -= patches.mean(axis=(-2, -1), keepdims=True)
        covariance = np.einsum("ijkl,kl->ij", patches, template)
        contrast = np.einsum("ijkl,ijkl->ij", patches, patches)
        score = covariance / np.sqrt(np.maximum(contrast * power, 1))
        distance = np.hypot(np.arange(left, right + 1)[None, :] - x, np.arange(top, bottom + 1)[:, None] - y)
        row, col = np.unravel_index(np.argmax(score - .12 * distance / search), score.shape)
        if score[row, col] < (.78 if lost else .60):
            missed += 1
            if missed >= 3:
                x, y = anchor_x, anchor_y
                lost = True
            continue
        next_x, next_y = left + int(col), top + int(row)
        if missed and not lost:
            for gap in range(1, missed + 1):
                ratio = gap / (missed + 1)
                found.append((index - (missed + 1 - gap) * step,
                              x + (next_x - x) * ratio, y + (next_y - y) * ratio))
        missed, lost = 0, False
        x, y = next_x, next_y
        found.append((index, x, y))
    return found
