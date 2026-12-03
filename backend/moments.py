import re
from bisect import bisect_left, bisect_right
from collections import Counter


RANKING_VERSIONS = {"funny": 2, "random": 1}
WORD = re.compile(r"[^\W\d_]+", re.UNICODE)
STOP_WORDS = set((
    "ada aja akan aku anda apa apabila atau baik bang banget baru belom belum bener buat bisa bukan cuma "
    "dah dalam dan dari deh dengan dia di dong dulu eh enggak gak ga gimana gini gitu gua gue iya ini itu jadi "
    "juga kalau kan kamu kayak kaya ke kenapa kok lagi lah lo lu mah masa mau nih nggak oh orang pada pak pas "
    "sama saya sementara sih soalnya sudah tapi terus tidak tuh udah untuk waktu ya yang you the that this "
    "then was with they have like about just because"
).split())
SWERVE = re.compile(
    r"\b(?:tiba[- ]tiba|tau[- ]tau|ternyata|padahal|malah|bukannya|lah kok|kok bisa|"
    r"ngapain|masa sih|bayangin|bayangkan|coba tebak|jangan[- ]jangan|"
    r"plot twist|what if|imagine|out of nowhere|for some reason|turns out|instead)\b", re.I,
)
QUESTION = re.compile(r"(?:\?|^(?:kenapa|mengapa|gimana|kok|masa|serius|what|why|how|wait)\b)", re.I)
STORY = re.compile(
    r"\b(?:waktu itu|suatu hari|gue pernah|gua pernah|aku pernah|ceritanya|kata dia|dia bilang|"
    r"pas gue|pas aku|kemarin|dulu|one day|he said|she said)\b", re.I,
)
DEPENDENT = re.compile(r"^(?:dan|terus|tapi|karena|soalnya|makanya|iya|hmm|and|but|because)\b", re.I)
PROMOTION = re.compile(r"\b(?:klik link|link di deskripsi|kode promo|jangan lupa subscribe|disponsori)\b", re.I)
LAUGH_TOKEN = re.compile(r"(?:ha){2,}|(?:he){2,}|(?:wk){2,}|wkw+k|laughter", re.I)
SENTENCE_END = (".", "?", "!", "…")


def _terms(text):
    return {word for word in WORD.findall(text.lower())
            if len(word) >= 3 and word not in STOP_WORDS and not LAUGH_TOKEN.fullmatch(word)}


def _caption(text):
    value = " ".join(text.split())
    return value if len(value) <= 40 else value[:39].rsplit(" ", 1)[0] + "…"


def _speech_through(lines, deadline):
    parts = []
    last_end = None
    for line in lines:
        if line["start_ms"] >= deadline:
            break
        if line["end_ms"] <= deadline:
            parts.append(line["text"].strip())
            last_end = max(last_end or 0, line["end_ms"])
        else:
            words = [word for word in (line.get("words") or ()) if word["end_ms"] <= deadline]
            if words:
                parts.append(" ".join(word["text"].strip() for word in words))
                last_end = max(last_end or 0, words[-1]["end_ms"])
    return " ".join(parts), last_end


def _punchline(speech, times, reaction):
    onset = reaction["start_ms"]
    first = bisect_left(times, onset - 8500)
    last = bisect_right(times, onset + 350)
    best = None
    for index in range(first, last):
        text, end = _speech_through([speech[index]], onset + 1150)
        terms = _terms(text)
        if not terms or len(set(WORD.findall(text.lower()))) < 3 or end is None or not onset - 2800 <= end <= onset + 1150:
            continue
        if PROMOTION.search(text):
            continue
        score = (1.35 - abs(end - onset) / 2200 + .23 * min(4, len(terms))
                 + .75 * bool(SWERVE.search(text)) + .22 * bool(QUESTION.search(text)))
        if best is None or score > best[0]:
            best = (score, index, text, end)
    return best


def _proposals(speech, reactions, duration, mode):
    times = [line["start_ms"] for line in speech]
    terms = [_terms(line["text"]) for line in speech]
    frequency = Counter(term for line in terms for term in line)
    for reaction in reactions:
        onset = reaction["start_ms"]
        if mode == "funny" and reaction["peak_score"] < .44 and reaction["sustained_ms"] < 1440:
            continue
        punchline = _punchline(speech, times, reaction)
        if punchline is None:
            continue
        punch_score, punch, punch_text, punch_end = punchline
        end = min(duration, max(reaction["end_ms"], punch_end) + 450)
        first = bisect_left(times, onset - 21_000)
        best = None
        for index in range(first, punch + 1):
            start = max(0, times[index] - 120)
            if end - start < 4200 or onset - start < 2350:
                continue
            opening, _ = _speech_through(speech[index:bisect_left(times, start + 3000)], start + 3000)
            opening_terms = _terms(opening)
            if not opening_terms or PROMOTION.search(opening):
                continue
            setup = " ".join(line["text"] for line in speech[index:punch])
            if len(WORD.findall(setup)) < 4 and not (len(WORD.findall(punch_text)) >= 7 and SWERVE.search(punch_text)):
                continue
            context_lines = speech[index:punch + 1]
            longest_pause = max((right["start_ms"] - left["end_ms"] for left, right in zip(context_lines, context_lines[1:])), default=0)
            if longest_pause > 3500:
                continue
            previous = speech[index - 1] if index else None
            pause = times[index] - previous["end_ms"] if previous else 1000
            clean = previous is None or pause >= 240 or previous["text"].rstrip().endswith(SENTENCE_END)
            swerve = bool(SWERVE.search(opening))
            question = bool(QUESTION.search(opening))
            dependent = bool(DEPENDENT.search(opening))
            if mode == "funny":
                score = (3.2 * reaction["score"] + punch_score + .6 * clean - .65 * dependent
                         + .75 * bool(STORY.search(opening)) + .35 * (question or swerve)
                         - abs(onset - start - 8000) / 6200 - max(0, longest_pause) / 3500)
            else:
                earlier = bisect_left(times, start - 32_000)
                prior_terms = set().union(*terms[earlier:index])
                new_terms = opening_terms - prior_terms
                rare = sum(frequency[word] <= max(3, len(speech) // 50) for word in new_terms)
                novelty = len(new_terms) / len(opening_terms)
                if not clean or len(WORD.findall(opening)) < 4 or len(opening_terms) < 2:
                    continue
                if not swerve and (novelty < .5 or (len(opening_terms) < 3 and not question) or (rare < 2 and not question)):
                    continue
                score = (2.5 * swerve + 1.25 * question + 1.8 * novelty + .48 * min(rare, 4)
                         + .95 * reaction["score"] + .48 * punch_score - .85 * dependent
                         - abs(onset - start - 6500) / 8500 - max(0, longest_pause) / 4200)
            if duration >= 600_000 and (start < 45_000 or end > duration - 16_000):
                score -= 1.9  # Long episodes often open with repeated teasers and end with credits.
            if best is None or score > best[0]:
                moment = {"start_ms": start, "end_ms": end, "label": _caption(opening), "reaction_ms": onset}
                best = score, moment
        if best is not None:
            yield best


def _best_moments(proposals, seen_reactions=()):
    selected = []
    def priority(item):
        score, moment = item
        return score - 1.30 * (moment["reaction_ms"] in seen_reactions)

    for _, moment in sorted(proposals, key=priority, reverse=True):
        if any(moment["start_ms"] < other["end_ms"] and other["start_ms"] < moment["end_ms"] for other in selected):
            continue
        selected.append(moment)
        if len(selected) == 5:
            break
    return selected


def select_moments(segments, reactions, duration, mode):
    speech = sorted((line for line in segments if line["text"].strip()), key=lambda line: line["start_ms"])
    proposals = _proposals(speech, reactions, duration, mode)
    if mode == "funny":
        return _best_moments(proposals)
    funniest = _best_moments(_proposals(speech, reactions, duration, "funny"))
    return _best_moments(proposals, {moment["reaction_ms"] for moment in funniest})
