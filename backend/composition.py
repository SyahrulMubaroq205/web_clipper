from .schema import CaptionPlacement, RankingStyle, SplitPanel


def split_panels(clip, has_camera):
    composition = clip.composition
    top, bottom = composition.split_top, composition.split_bottom
    if top is None and has_camera:
        # Legacy webcam offsets are relative to the project timeline.
        top = SplitPanel(source="camera", offset_ms=composition.offset_ms - clip.start_ms)
    return top or SplitPanel(), bottom or SplitPanel()


def uses_camera(clip, has_camera):
    composition = clip.composition
    if composition.audio == "camera" or (composition.mode == "pip" and has_camera):
        return True
    return composition.mode == "split" and any(panel.source == "camera" for panel in split_panels(clip, has_camera))


def rank_clip(clip, title, rank, *, total=5):
    existing = clip.ranking
    label = existing.label if existing else clip.title[:40]
    clip.ranking = RankingStyle(title=title, rank=rank, label=label, total=total)
    clip.composition.mode = "fit"
    clip.composition.aspect_ratio = "9:16"
    clip.composition.fit_backdrop = True
    if not existing:
        clip.style.size = 72
        clip.style.color = "yellow"
        clip.style.bold = True
        clip.style.background = False
    if not clip.style.placement:
        clip.style.placement = CaptionPlacement(x=.55, y=.75)
    if clip.speaker:
        clip.speaker.enabled = False
