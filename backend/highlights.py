import re
from bisect import bisect_left, bisect_right


HOOK = re.compile(r"\b(cara|ternyata|kenapa|bagaimana|akhirnya|jangan|rahasia|penting|tips|why|how|first|finally|never|here is|the trick|important)\b", re.I)


def suggest(segments, duration):
    proposals = []
    ends = [segment["end_ms"] for segment in segments]
    for index, first in enumerate(segments):
        start = max(0, first["start_ms"] - 200)
        earliest = max(index, bisect_left(ends, start + 20_000))
        latest = bisect_right(ends, start + 59_800)
        best = None
        for last_index in range(earliest, latest):
            window = segments[index:last_index + 1]
            last = window[-1]
            end = min(duration, last["end_ms"] + 200)
            if end - start < 20_000:
                continue
            gaps = [max(0, right["start_ms"] - left["end_ms"]) for left, right in zip(window, window[1:])]
            longest = max(gaps, default=0)
            text = " ".join(segment["text"] for segment in window)
            if len(text.split()) < 18 or sum(gaps) / (end - start) > 0.55:
                continue
            hook = bool(HOOK.search(first["text"]))
            complete = last["text"].endswith((".", "!", "?", "…"))
            clean_open = index == 0 or segments[index - 1]["text"].endswith((".", "!", "?", "…"))
            score = 3 * hook + 1.7 * complete + clean_open - longest / 2500 - abs(end - start - 35000) / 25000
            reason = "Ada frasa pembuka yang menarik." if hook else "Bagian dengan pembahasan yang berurutan."
            if complete:
                reason += " Berakhir di batas kalimat."
            if longest < 1400:
                reason += " Jeda antarucapan singkat."
            compact = text[:217].rsplit(" ", 1)[0] + "…" if len(text) > 220 else text
            item = {"start_ms": start, "end_ms": end, "excerpt": compact, "reason": reason}
            if best is None or score > best[0]:
                best = (score, item)
        if best:
            proposals.append(best)

    selected = []
    for _, item in sorted(proposals, key=lambda entry: -entry[0]):
        start, end = item["start_ms"], item["end_ms"]
        overlaps = any(
            min(end, other["end_ms"]) - max(start, other["start_ms"]) >
            0.33 * min(end - start, other["end_ms"] - other["start_ms"])
            for other in selected
        )
        if not overlaps:
            selected.append(item)
        if len(selected) == 5:
            break
    return sorted(selected, key=lambda item: item["start_ms"])

