from .schema import ClipInput


def rebase(clip: ClipInput, offset=0):
    for cue in sorted(clip.tracks.get(clip.track, []), key=lambda value: value.start_ms):
        start = max(cue.start_ms, clip.start_ms)
        end = min(cue.end_ms, clip.end_ms)
        if start < end:
            yield offset + start - clip.start_ms, offset + end - clip.start_ms, cue.text


def srt_time(ms):
    seconds, remainder = divmod(ms, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02},{remainder:03}"


def write_srt(path, cues):
    with path.open("w", encoding="utf-8", newline="\n") as output:
        for number, (start, end, text) in enumerate(cues, 1):
            lines = "\n".join(line.strip() for line in text.splitlines() if line.strip())
            if lines:
                output.write(f"{number}\n{srt_time(start)} --> {srt_time(end)}\n{lines}\n\n")


def compact_captions(segment, start, end):
    words = segment.get("words") or []
    if not words:
        yield segment
        return
    line = []
    for word in words:
        if word["start_ms"] >= end or word["end_ms"] <= start:
            continue
        if line and (len(line) >= 6 or len("".join(item["text"] for item in line) + word["text"]) > 34
                     or word["end_ms"] - line[0]["start_ms"] > 2500 or word["start_ms"] - line[-1]["end_ms"] > 450):
            yield {"start_ms": line[0]["start_ms"], "end_ms": line[-1]["end_ms"], "text": "".join(item["text"] for item in line).strip()}
            line = []
        line.append(word)
    if line:
        yield {"start_ms": line[0]["start_ms"], "end_ms": line[-1]["end_ms"], "text": "".join(item["text"] for item in line).strip()}


def from_segments(segments, start, end, *, compact=False, words=False):
    nearby = (segment for segment in segments if segment["start_ms"] < end and start < segment["end_ms"])
    if words:
        cues = (word for segment in nearby for word in (segment.get("words") or (segment,)))
    elif compact:
        cues = (cue for segment in nearby for cue in compact_captions(segment, start, end))
    else:
        cues = nearby
    return [
        {"start_ms": max(start, item["start_ms"]), "end_ms": min(end, item["end_ms"]), "text": text}
        for item in cues if (text := item["text"].strip()) and max(start, item["start_ms"]) < min(end, item["end_ms"])
    ][:1000]


def ass_text(text):
    clean = "".join(char for char in text if char.isprintable())
    return clean.replace("\\", "\\\u2060").replace("{", r"\{").replace("}", r"\}")


def write_ass(path, width, height, styles, dialogue, *, wrap):
    path.write_text(
        f"[Script Info]\nScriptType: v4.00+\nWrapStyle: {wrap}\n"
        f"PlayResX: {width}\nPlayResY: {height}\nScaledBorderAndShadow: yes\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: {styles}\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        + "".join(f"Dialogue: {line}\n" for line in dialogue),
        encoding="utf-8",
    )


def ass_time(ms):
    seconds, cs = divmod(ms // 10, 100)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{seconds:02}.{cs:02}"


def spaced_words(cues):
    for start, end, text in cues:
        words = text.split()
        for index, word in enumerate(words):
            left = start + (end - start) * index // len(words)
            right = start + (end - start) * (index + 1) // len(words)
            if left < right:
                yield left, right, word


def write_positioned_captions(path, style, cues, width, height, *, ranking=False):
    position = style.placement
    x = max(.08, min(.92, position.x if position else .55))
    y = max(.04, min(.96, position.y if position else .75))
    margin = round(width * max(.05, .525 - min(x, 1 - x)))
    size = max(1, round(style.size * height / 1920))
    primary = {"white": "&H00FFFFFF", "yellow": "&H0052D5FF" if ranking else "&H0000FFFF"}[style.color]
    bold = -1 if style.bold else 0
    border = 3 if style.background else 1
    outline = max(1, round(size * (.13 if ranking else .085)))
    rim = "&H00080A10" if ranking else "&H60000000"
    styles = (f"Caption,Arial,{size},{primary},{primary},{rim},&H60000000,"
              f"{bold},0,0,0,100,100,0,0,{border},{outline},0,5,{margin},{margin},0,1")
    anchor = f"{{\\pos({round(width * x)},{round(height * y)})}}"
    dialogue = []
    events = spaced_words(cues) if ranking else cues
    for start, end, text in events:
        lines = [ass_text(line.strip()) for line in text.splitlines() if line.strip()]
        if lines:
            value = r"\N".join(lines)
            dialogue.append(f"0,{ass_time(start)},{ass_time(end + 9)},Caption,,0,0,0,,{anchor}{value}")
    write_ass(path, width, height, styles, dialogue, wrap=0)


def write_ranking(path, ranking, duration_ms, width, height):
    margin = round(width * .055)
    styles = (f"Ranking,Arial,32,&H0052D5FF,&H0052D5FF,&H00080A10,&H00080A10,"
              f"-1,0,0,0,100,100,0,0,1,3,0,8,{margin},{margin},0,1")
    end = ass_time(duration_ms + 9)
    title_size = round(min(width * .078, height * .044))
    number_size = round(min(width * .073, height * .041))
    title = ass_text(ranking.title.upper())
    dialogue = []

    def line(alignment, x, y, size, border, text, color="52D5FF"):
        design = f"{{\\an{alignment}\\pos({x},{y})\\fs{size}\\bord{border}\\1c&H{color}&}}"
        dialogue.append(f"0,0:00:00.00,{end},Ranking,,0,0,0,,{design}{text}")

    line(8, width // 2, round(height * .058), title_size, max(1, round(title_size * .09)), title)
    label = ass_text(" ".join(ranking.label.split()))
    label_size = round(min(width * .041, height * .028, width * .74 / max(1, .72 * len(ranking.label))))
    for rank in range(1, ranking.total + 1):
        y = round(height * (.245 + .104 * (rank - 1)))
        line(4, margin, y, number_size, max(1, round(number_size * .10)), f"{rank}.",
             "67E3FF" if rank == ranking.rank else "52D5FF")
        if rank == ranking.rank and label:
            line(4, round(width * .169), y, label_size, max(1, round(label_size * .10)), label, "FFFFFF")
    write_ass(path, width, height, styles, dialogue, wrap=0)


def write_watermark(path, watermark, width, height, *, top=.04):
    align = 7 if watermark.position == "top-left" else 9
    margin = round(width * .05)
    styles = (f"Brand,Arial,{round(min(width, height) * .035)},&H22FFFFFF,&H22FFFFFF,&H50080A0C,&H50080A0C,"
              f"-1,0,0,0,100,100,0,0,3,{max(2, round(min(width, height) * .007))},0,{align},{margin},{margin},{round(height * top)},1")
    dialogue = [f"0,0:00:00.00,999:00:00.00,Brand,,0,0,0,,{ass_text(watermark.text)}"]
    write_ass(path, width, height, styles, dialogue, wrap=2)

