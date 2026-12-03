import json
import math
import shutil
import subprocess
import wave
from pathlib import Path

from .composition import split_panels, uses_camera
from .schema import ASPECT_PARTS, ClipInput, Crop
from .subtitles import rebase, write_positioned_captions, write_ranking, write_srt, write_watermark


MEDIA_EXTENSIONS = {".mp4", ".mov", ".webm"}
DISK_RESERVE = 128 * 1024**2
FPS = 30
AUDIO_RATE = 48000
SQUARE_PIXELS = "scale=w='if(gt(sar,0),max(2,trunc(iw*sar/2)*2),iw)':h=ih,setsar=1"


class MediaError(Exception):
    pass


def require_space(path, needed=0):
    if shutil.disk_usage(path).free < needed + DISK_RESERVE:
        raise MediaError("Ruang disk tidak cukup. Kosongkan ruang lalu coba lagi.")


def probe(settings, path: Path):
    try:
        result = subprocess.run(
            [settings.ffprobe, "-v", "error", "-protocol_whitelist", "file,pipe", "-format_whitelist", "mov,matroska,webm", "-show_streams",
             "-show_format", "-of", "json", str(path)],
            capture_output=True, timeout=25, check=True,
        )
    except FileNotFoundError as error:
        raise MediaError("ffprobe belum ditemukan. Jalankan setup FFmpeg.") from error
    except (subprocess.SubprocessError, OSError) as error:
        raise MediaError("File video tidak bisa dibaca oleh ffprobe.") from error

    info = json.loads(result.stdout)
    streams = info.get("streams", [])
    video = next((s for s in streams if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")), None)
    if not video:
        raise MediaError("File ini tidak memiliki trek video.")
    try:
        track_duration = video.get("duration")
        duration = float(info["format"]["duration"] if track_duration in (None, "N/A") else track_duration)
        duration_ms = round(duration * 1000)
        width, height = int(video["width"]), int(video["height"])
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        raise MediaError("Durasi atau dimensi video tidak dapat dibaca.") from error
    if not 0 < duration_ms <= 2**31 - 1 or min(width, height) < 2:
        raise MediaError("Video tidak memiliki durasi atau dimensi yang didukung.")
    rotation = next((int(s["rotation"]) for s in video.get("side_data_list", []) if "rotation" in s), int(video.get("tags", {}).get("rotate", 0))) % 360
    if rotation in (90, 270):
        width, height = height, width
    audio = next((s for s in streams if s["codec_type"] == "audio"), None)
    format_name = info.get("format", {}).get("format_name", "")
    rate = video.get("avg_frame_rate", "0/0").split("/")
    fps = int(rate[0]) / int(rate[1]) if len(rate) == 2 and int(rate[1]) else None
    return {
        "duration_ms": duration_ms, "width": width, "height": height,
        "video_stream": video["index"], "audio_stream": audio["index"] if audio else None,
        "codec": video["codec_name"], "audio_codec": audio["codec_name"] if audio else None,
        "pixel_format": video.get("pix_fmt"), "fps": fps, "format": format_name,
        "browser_ready": path.suffix.lower() == ".mp4" and video["codec_name"] == "h264"
        and video.get("pix_fmt") in {"yuv420p", "yuvj420p"} and (not audio or audio["codec_name"] == "aac"),
    }


def seconds(ms):
    return f"{ms / 1000:.6f}"


def ffmpeg_base(settings):
    return [settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-filter_threads", str(settings.threads),
            "-filter_complex_threads", str(settings.threads)]


def media_input(settings, path, start_ms=0):
    return ["-protocol_whitelist", "file,pipe", "-threads", str(settings.threads), "-ss", seconds(start_ms), "-i", str(path)]


def video_options(settings, quality):
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(quality), "-pix_fmt", "yuv420p",
            "-threads", str(settings.threads), "-movflags", "+faststart"]


def crop_filter(crop: Crop):
    return (
        f"crop=w='max(2,trunc(iw*{crop.w}/2)*2)':h='max(2,trunc(ih*{crop.h}/2)*2)':"
        f"x='min(iw-ow,trunc(iw*{crop.x}/2)*2)':y='min(ih-oh,trunc(ih*{crop.y}/2)*2)'"
    )


def scale_filter(width, height, fit=False):
    direction = "decrease" if fit else "increase"
    size = f"{width}:{height}"
    frame = f"pad={size}:(ow-iw)/2:(oh-ih)/2:color=black" if fit else f"crop={size}"
    return (f"scale={size}:force_original_aspect_ratio={direction}:force_divisible_by=2,"
            f"{frame},setsar=1,fps={FPS},format=yuv420p")


def even(value):
    return max(2, round(value / 2) * 2)


def frame_dimensions(aspect_ratio, short_edge):
    width, height = ASPECT_PARTS[aspect_ratio]
    factor = short_edge // min(width, height)
    factor -= factor % 2  # Keep both dimensions even for yuv420p.
    return width * factor, height * factor


def video_seek(asset, start_ms):
    info = asset["info"]
    frame_ms = math.ceil(1000 / (info["fps"] or FPS))
    return min(start_ms, max(0, info["duration_ms"] - 2 * frame_ms))


def video_window(asset, start, end):
    valid_start = max(0, start)
    valid_end = min(end, asset["info"]["duration_ms"])
    return valid_start, max(0, valid_end - valid_start), max(0, -start)


def camera_window(camera, clip):
    offset = clip.composition.offset_ms
    return video_window(camera, clip.start_ms - offset, clip.end_ms - offset)


def audio_asset(source, camera, clip):
    audio = clip.composition.audio
    if audio == "source" and source["info"]["audio_stream"] is not None:
        return "source"
    if audio == "camera" and camera and camera["info"]["audio_stream"] is not None and camera_window(camera, clip)[1]:
        return "camera"
    return None


def subtitle_filter(clip):
    style = clip.style
    alignment = {"bottom": 2, "middle": 5, "top": 8}[style.position]
    color = "&H0000FFFF" if style.color == "yellow" else "&H00FFFFFF"
    border = 3 if style.background else 1
    bold = -1 if style.bold else 0
    return (
        "subtitles=caption.srt:charenc=UTF-8:force_style='FontName=Arial,"
        f"FontSize={round(style.size * 288 / 1920)},PrimaryColour={color},OutlineColour=&H80000000,"
        f"Alignment={alignment},MarginV=19,MarginL=13,MarginR=13,BorderStyle={border},Outline=2,Shadow=0,Bold={bold}'"
    )


def split_focus_filter(width, height, panel):
    # Apply zoom before scaling to keep intermediate frames small.
    crop_width = f"max(2,trunc(min(iw,ih*{width}/{height})/{panel.zoom}/2)*2)"
    crop_height = f"max(2,trunc(min(ih,iw*{height}/{width})/{panel.zoom}/2)*2)"
    return (f"crop=w='{crop_width}':h='{crop_height}':x='(iw-ow)*{panel.focus_x}':y='(ih-oh)*{panel.focus_y}',"
            f"scale={width}:{height},setsar=1,fps={FPS},format=yuv420p")


def split_visual(graph, add_input, camera, split_assets, clip, width, height, frames, source_video):
    comp = clip.composition
    top_height = even(height * comp.split)
    duration = clip.end_ms - clip.start_ms
    length = frames / FPS
    panels = split_panels(clip, camera is not None)
    sides = ("top", "bottom")
    crops = (comp.camera, comp.main)
    heights = (top_height, height - top_height)
    streams, windows = [], []
    for panel in panels:
        if panel.source == "project":
            streams.append(source_video)
            windows.append(None)
            continue
        asset = camera if panel.source == "camera" else split_assets.get(panel.source)
        if asset is None:
            raise MediaError("Video area Split tidak tersedia. Pilih sumber lain.")
        start, span, delay = video_window(asset, -panel.offset_ms, duration - panel.offset_ms)
        windows.append((span, delay))
        streams.append(f"[{add_input(asset, start)}:{asset['info']['video_stream']}]" if span else None)
    if streams[0] and streams[0] == streams[1]:
        graph.append(f"{streams[0]}split=2[top_raw][bottom_raw]")
        streams = ["[top_raw]", "[bottom_raw]"]

    for side, crop, panel, h, stream, window in zip(sides, crops, panels, heights, streams, windows):
        transform = f"{SQUARE_PIXELS},{crop_filter(crop)},{split_focus_filter(width, h, panel)}"
        if window is None:
            graph.append(f"{stream}setpts=PTS-STARTPTS,{transform},tpad=stop_mode=clone:stop_duration=1[{side}]")
            continue
        black = f"color=c=black:s={width}x{h}:r={FPS}:d={length:.9f}"
        if not stream:
            graph.append(f"{black}[{side}]")
            continue
        span, delay = window
        graph.extend((
            f"{black}[{side}_base]",
            f"{stream}setpts=PTS-STARTPTS,trim=duration={seconds(span)},{transform},setpts=PTS+{seconds(delay)}/TB[{side}_video]",
            f"[{side}_base][{side}_video]overlay=eof_action=pass:repeatlast=0[{side}]",
        ))
    graph.append("[top][bottom]vstack=inputs=2[composed]")


def fit_visual(graph, video, crop, width, height, *, ranking=False):
    low = scale_filter(even(width / 8), even(height / 8))
    if ranking:
        foreground = scale_filter(width, even(height * .52))
        location = f"0:{round(height * .20)}"
    else:
        foreground = f"scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1,fps={FPS},format=yuv420p"
        location = "(W-w)/2:(H-h)/2"
    graph.extend((
        f"{video}setpts=PTS-STARTPTS,{SQUARE_PIXELS},{crop_filter(crop)},split=2[blur_raw][fit_raw]",
        f"[blur_raw]{low},gblur=sigma=3,eq=contrast=.42:brightness=-.29:saturation=.75,scale={width}:{height}[backdrop]",
        f"[fit_raw]{foreground}[fit]",
        f"[backdrop][fit]overlay={location}:shortest=1,tpad=stop_mode=clone:stop_duration=1[main]",
    ))


def speaker_windows(clip):
    speaker = clip.speaker
    if not speaker or not speaker.enabled:
        return {}
    windows = {}
    if speaker.locked_person is not None:
        windows[speaker.locked_person] = [(0, clip.end_ms - clip.start_ms)]
    else:
        ends = [cut.at_ms for cut in speaker.cuts[1:]] + [clip.end_ms]
        for cut, end in zip(speaker.cuts, ends):
            left, right = max(clip.start_ms, cut.at_ms), min(clip.end_ms, end)
            if cut.person is not None and left < right:
                windows.setdefault(cut.person, []).append((left - clip.start_ms, right - clip.start_ms))
    visible = {}
    for person, turns in windows.items():
        track = speaker.people[person].tracking
        if not track:
            visible[person] = turns
            continue
        spans = []
        start = None
        for frame in track:
            if frame.point is not None and start is None:
                start = frame.at_ms - clip.start_ms
            elif frame.point is None and start is not None:
                spans.append((start, frame.at_ms - clip.start_ms))
                start = None
        if start is not None:
            spans.append((start, clip.end_ms - clip.start_ms))
        sections = [(max(left, start), min(right, stop)) for left, right in turns for start, stop in spans
                    if max(left, start) < min(right, stop)]
        if sections:
            visible[person] = sections
    return visible


def speaker_coordinate(person, axis, start_ms):
    frames = person.tracking or person.adjustments
    base = f"{getattr(person, axis):.7f}"
    expressions = [base]
    for index, frame in enumerate(frames):
        if frame.point is None:
            expressions.append(base)
            continue
        value = getattr(frame.point, axis)
        following = frames[index + 1] if index + 1 < len(frames) else None
        if person.tracking and following and following.point:
            delta = getattr(following.point, axis) - value
            slope = delta / ((following.at_ms - frame.at_ms) / 1000)
            expressions.append(f"({value:.7f}+({slope:.7f})*(t-({seconds(frame.at_ms - start_ms)})))")
        else:
            expressions.append(f"{value:.7f}")

    def choose(left, right):
        if left == right:
            return expressions[left]
        middle = (left + right) // 2
        boundary = seconds(frames[middle].at_ms - start_ms)
        return f"if(lt(t,{boundary}),{choose(left, middle)},{choose(middle + 1, right)})"

    return choose(0, len(frames))


def speaker_visual(graph, clip, windows, composed, width, height):
    bubble = clip.speaker.bubble
    diameter = even(min(width, height) * bubble.size)
    side = f"max(2,trunc(min(iw,ih)*{clip.speaker.size}/2)*2)"
    mask = ("color=c=white:s={0}x{0}:r={1}:d=0.034,format=gray,"
            "geq=lum='if(lte((X-(W-1)/2)^2+(Y-(H-1)/2)^2,((W-2)/2)^2),255,0)'").format(diameter, FPS)
    inputs = {person: f"speaker_raw{person}" for person in windows} if len(windows) > 1 else {next(iter(windows)): "speaker_raw"}
    if len(inputs) > 1:
        graph.append(f"[speaker_raw]split={len(inputs)}" + "".join(f"[{name}]" for name in inputs.values()))
    for person, times in windows.items():
        point = clip.speaker.people[person]
        margin = round(width * .05)
        x = round((width - diameter) * bubble.x) if bubble.x is not None else (
            margin if point.x < .4 else width - diameter - margin if point.x > .6 else (width - diameter) // 2
        )
        y = round((height - diameter) * bubble.y) if bubble.y is not None else min(height - diameter, round(height * .69 - diameter / 2))
        target_x = speaker_coordinate(point, "x", clip.start_ms)
        target_y = speaker_coordinate(point, "y", clip.start_ms)
        enable = "+".join(f"gte(t,{seconds(left)})*lt(t,{seconds(right)})" for left, right in times)
        graph.extend((
            f"[{inputs[person]}]setpts=PTS-STARTPTS,{SQUARE_PIXELS},crop=w='{side}':h='{side}':"
            f"x='clip(iw*{target_x}-ow/2,0,iw-ow)':y='clip(ih*{target_y}-oh*.68,0,ih-oh)',"
            f"scale={diameter}:{diameter},setsar=1,fps={FPS},format=yuv420p,tpad=stop_mode=clone:stop_duration=1[face{person}]",
            f"{mask}[mask{person}]",
            f"[face{person}][mask{person}]alphamerge[bubble{person}]",
            f"[{composed}][bubble{person}]overlay=x={x}:y={y}:enable='{enable}'[speaker_out{person}]",
        ))
        composed = f"speaker_out{person}"
    return composed


def encode_part(settings, run, folder, source, camera, split_assets, clip, width, height, frames, *, burn, with_audio, preview):
    comp = clip.composition
    mode = comp.mode
    length = frames / FPS
    source_path = settings.path(source["path"])
    source_seek = video_seek(source, clip.start_ms)
    inputs = media_input(settings, source_path, source_seek)
    indexes = {(source["id"], source_seek): 0}

    def add_input(asset, start):
        key = (asset["id"], start)
        if key not in indexes:
            indexes[key] = len(indexes)
            inputs.extend(media_input(settings, settings.path(asset["path"]), start))
        return indexes[key]

    graph = []
    camera_needed = mode == "pip"
    audio = audio_asset(source, camera, clip) if with_audio else None
    camera_start, camera_span, delay = camera_window(camera, clip) if camera else (0, 0, 0)
    camera_index = add_input(camera, camera_start) if camera and camera_span and (camera_needed or audio == "camera") else None

    video = f"[0:{source['info']['video_stream']}]"
    windows = speaker_windows(clip)
    if windows:
        graph.append(f"{video}split=2[speaker_base][speaker_raw]")
        video = "[speaker_base]"
    if camera_needed and (not camera or camera_index == 0):
        graph.append(f"{video}split=2[main_raw][cam_raw]")
        video = "[main_raw]"

    composed = "main"
    if mode == "split":
        split_visual(graph, add_input, camera, split_assets, clip, width, height, frames, video)
        composed = "composed"
    elif mode == "fit" and comp.fit_backdrop:
        fit_visual(graph, video, comp.main, width, height, ranking=bool(clip.ranking))
    else:
        graph.append(f"{video}setpts=PTS-STARTPTS,{SQUARE_PIXELS},{crop_filter(comp.main)},{scale_filter(width, height, mode == 'fit')}"
                     ",tpad=stop_mode=clone:stop_duration=1[main]")
    if camera_needed:
        cam_width = even(width * comp.pip_width)
        cam_height = even(cam_width * 9 / 16)
        cam_scale = f"{SQUARE_PIXELS},{crop_filter(comp.camera)},{scale_filter(cam_width, cam_height)}"
        if not camera:
            graph.append(f"[cam_raw]setpts=PTS-STARTPTS,{cam_scale},tpad=stop_mode=clone:stop_duration=1[cam]")
        else:
            graph.append(f"color=c=black:s={cam_width}x{cam_height}:r={FPS}:d={length:.9f}[black]")
            if camera_index is not None:
                raw_camera = "[cam_raw]" if camera_index == 0 else f"[{camera_index}:{camera['info']['video_stream']}]"
                graph += [
                    f"{raw_camera}setpts=PTS-STARTPTS,trim=duration={seconds(camera_span)},"
                    f"{cam_scale},setpts=PTS+{seconds(delay)}/TB[cam_frames]",
                    "[black][cam_frames]overlay=eof_action=pass:repeatlast=0[cam]",
                ]
            else:
                graph.append("[black]null[cam]")
        x = min(width - cam_width, round(width * comp.pip_x))
        y = min(height - cam_height, round(height * comp.pip_y))
        graph.append(f"[main][cam]overlay=x={x}:y={y}:repeatlast=0[composed]")
        composed = "composed"

    if windows:
        composed = speaker_visual(graph, clip, windows, composed, width, height)

    if clip.ranking:
        write_ranking(folder / "ranking.ass", clip.ranking, round(length * 1000), width, height)
        graph.append(f"[{composed}]ass=ranking.ass[ranked]")
        composed = "ranked"

    cues = list(rebase(clip))
    if burn and cues:
        if clip.style.placement or clip.ranking:
            write_positioned_captions(folder / "caption.ass", clip.style, cues, width, height, ranking=bool(clip.ranking))
            graph.append(f"[{composed}]ass=caption.ass[video]")
        else:
            write_srt(folder / "caption.srt", cues)
            graph.append(f"[{composed}]{subtitle_filter(clip)}[video]")
        composed = "video"

    if clip.watermark and clip.watermark.text:
        write_watermark(folder / "watermark.ass", clip.watermark, width, height, top=.17 if clip.ranking else .04)
        graph.append(f"[{composed}]ass=watermark.ass[branded]")
        composed = "branded"

    if with_audio:
        audio_filters = f"aresample={AUDIO_RATE},aformat=channel_layouts=stereo,asetpts=PTS-STARTPTS"
        if audio == "source":
            audio_start = (f"[0:{source['info']['audio_stream']}]atrim=start={seconds(clip.start_ms - source_seek)},"
                           f"{audio_filters}")
        elif audio == "camera":
            audio_start = (f"[{camera_index}:{camera['info']['audio_stream']}]{audio_filters},atrim=duration={seconds(camera_span)},"
                           f"adelay={delay}:all=1")
        else:
            audio_start = f"anullsrc=r={AUDIO_RATE}:cl=stereo"
        graph.append(f"{audio_start},apad,atrim=end_sample={frames * AUDIO_RATE // FPS}[audio]")

    filters = ["-filter_complex", ";".join(graph)]
    if windows:
        (folder / "graph.txt").write_text(filters[1], encoding="ascii")
        filters = ["-filter_complex_script", "graph.txt"]
    command = ffmpeg_base(settings) + inputs + filters + ["-map", f"[{composed}]",
        "-map_metadata", "-1", "-frames:v", str(frames)] + video_options(settings, 25 if preview else 19) + ["video.mp4"]
    # PCM intermediates avoid encoder delay at clip boundaries. AAC is encoded once after joining.
    if with_audio:
        command += ["-map", "[audio]", "-c:a", "pcm_s16le", "audio.wav"]
    run(command, folder, expected=length)


def join_audio(parts, path):
    with wave.open(str(path), "wb") as output:
        output.setparams((2, 2, AUDIO_RATE, 0, "NONE", "not compressed"))
        for part in parts:
            with wave.open(str(part / "audio.wav"), "rb") as source:
                while chunk := source.readframes(AUDIO_RATE):
                    output.writeframesraw(chunk)


def render(settings, context, payload, folder, *, preview):
    clips = [ClipInput.model_validate(clip) for clip in payload["clips"]]
    source, camera = payload["source"], payload.get("camera")
    split_assets = payload.get("split_assets", {})
    if not settings.path(source["path"]).is_file():
        raise MediaError("File sumber hilang. Pasangkan kembali file video.")
    if camera and any(uses_camera(clip, True) for clip in clips):
        if not settings.path(camera["path"]).is_file():
            raise MediaError("File webcam hilang. Pasangkan kembali file webcam.")
    if any(not settings.path(asset["path"]).is_file() for asset in split_assets.values()):
        raise MediaError("File area Split hilang. Pasangkan kembali atau pilih sumber lain.")
    aspect_ratio = payload.get("aspect_ratio", clips[0].composition.aspect_ratio)
    width, height = frame_dimensions(aspect_ratio, 540 if preview else payload["resolution"])
    frame_counts = [max(1, round((clip.end_ms - clip.start_ms) * FPS / 1000)) for clip in clips]
    duration = sum(frame_counts) / FPS
    with_audio = any(audio_asset(source, camera, clip) for clip in clips)
    require_space(settings.data, math.ceil(duration * (2_000_000 if not preview and payload["resolution"] == 1080 else 1_000_000)))
    parts, cues = [], []
    elapsed_frames = 0
    for index, (clip, frames) in enumerate(zip(clips, frame_counts), 1):
        context.check()
        part = folder / f"part-{index}"
        part.mkdir()
        parts.append(part)
        context.stage(f"Merender klip {index} dari {len(clips)}", 0.9 * elapsed_frames / sum(frame_counts))
        encode_part(settings, context.run, part, source, camera, split_assets, clip, width, height, frames,
                    burn=payload["burn"], with_audio=with_audio, preview=preview)
        offset = round(1000 * elapsed_frames / FPS)
        elapsed_frames += frames
        end = round(1000 * elapsed_frames / FPS)
        cues.extend((start, min(stop, end), text) for start, stop, text in rebase(clip, offset) if start < end)

    context.stage("Menggabungkan dan memeriksa hasil", 0.9)
    (folder / "concat.txt").write_text("".join(
        f"file part-{i}/video.mp4\nduration {frames / FPS:.6f}\n" for i, frames in enumerate(frame_counts, 1)
    ), encoding="ascii")
    command = ffmpeg_base(settings) + ["-f", "concat", "-safe", "1", "-i", "concat.txt"]
    if with_audio:
        join_audio(parts, folder / "combined.wav")
        command += ["-i", "combined.wav", "-map", "0:v:0", "-map", "1:a:0", "-c:a", "aac", "-b:a", "160k"]
    else:
        command += ["-map", "0:v:0", "-an"]
    context.run(command + ["-c:v", "copy", "-movflags", "+faststart", "output.mp4"], folder, expected=duration)
    output = probe(settings, folder / "output.mp4")
    if (output["width"], output["height"], output["codec"], output["pixel_format"], output["fps"]) != (width, height, "h264", "yuv420p", FPS):
        raise MediaError("Format hasil video tidak sesuai dengan konfigurasi ekspor.")
    if abs(output["duration_ms"] - duration * 1000) > 70 or bool(output["audio_stream"] is not None) != with_audio:
        raise MediaError("Durasi atau trek audio hasil tidak sesuai dengan klip.")
    results = {"mp4": folder / "output.mp4"}
    if payload["srt"]:
        write_srt(folder / "output.srt", cues)
        results["srt"] = folder / "output.srt"
    return results, output


def proxy(settings, context, asset, folder):
    source = settings.path(asset["path"])
    require_space(settings.data, min(asset["bytes"], 4 * 1024**3))
    context.stage("Membuat video yang kompatibel dengan browser")
    info = asset["info"]
    command = ffmpeg_base(settings) + media_input(settings, source) + ["-map", f"0:{info['video_stream']}",
        "-vf", f"{SQUARE_PIXELS},scale='min(1280,iw)':-2,setsar=1,format=yuv420p", "-map_metadata", "-1"]
    if info["audio_stream"] is not None:
        command += ["-map", f"0:{info['audio_stream']}", "-c:a", "aac", "-b:a", "128k"]
    context.run(command + video_options(settings, 25) + ["proxy.mp4"], folder, expected=info["duration_ms"] / 1000, progress=True)
    path = folder / "proxy.mp4"
    if not probe(settings, path)["browser_ready"]:
        raise MediaError("Hasil proxy tidak didukung browser.")
    return {"mp4": path}, {}

