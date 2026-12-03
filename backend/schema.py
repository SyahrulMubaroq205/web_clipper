from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .media_urls import media_url


Language = Literal["auto", "id", "en"]
Model = Literal["base", "small"]
Track = Literal["original", "id", "en"]
AspectRatio = Literal["9:16", "16:9", "1:1", "4:5"]
DEFAULT_ASPECT: AspectRatio = "9:16"
ASPECT_PARTS: dict[AspectRatio, tuple[int, int]] = {"9:16": (9, 16), "16:9": (16, 9), "1:1": (1, 1), "4:5": (4, 5)}
Unit = Annotated[float, Field(ge=0, le=1)]
Millis = Annotated[int, Field(ge=0, le=2**31 - 1, strict=True)]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AnalysisInput(Body):
    model: Model = "base"
    language: Language = "auto"


class YoutubeSourceInput(Body):
    reuse: bool
    asset_id: str = Field(min_length=1, max_length=64)


class RestoreSourceInput(Body):
    asset_id: str = Field(min_length=1, max_length=64)
    previous_asset_id: str | None = Field(default=None, min_length=1, max_length=64)


class Crop(Body):
    x: Unit = 0
    y: Unit = 0
    w: Annotated[float, Field(ge=0.05, le=1)] = 1
    h: Annotated[float, Field(ge=0.05, le=1)] = 1

    @model_validator(mode="after")
    def inside_frame(self):
        if self.x + self.w > 1.000001 or self.y + self.h > 1.000001:
            raise ValueError("Area crop harus berada di dalam frame")
        return self


class SplitPanel(Body):
    source: Literal["project", "camera"] | Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")] = "project"
    offset_ms: int = Field(default=0, ge=-(2**32), le=2**32, strict=True)
    zoom: float = Field(default=1, ge=1, le=4)
    focus_x: Unit = 0.5
    focus_y: Unit = 0.5


class Composition(Body):
    mode: Literal["crop", "fit", "split", "pip"] = "crop"
    aspect_ratio: AspectRatio = DEFAULT_ASPECT
    main: Crop = Field(default_factory=Crop)
    fit_backdrop: bool = False
    camera: Crop = Field(default_factory=Crop)
    split: float = Field(default=0.38, ge=0.2, le=0.75)
    split_top: SplitPanel | None = None
    split_bottom: SplitPanel | None = None
    pip_x: Unit = 0.62
    pip_y: Unit = 0.07
    pip_width: float = Field(default=0.32, ge=0.15, le=0.65)
    offset_ms: int = Field(default=0, ge=-3600000, le=3600000, strict=True)
    audio: Literal["source", "camera", "none"] = "source"

    @model_validator(mode="after")
    def pip_inside_frame(self):
        width, height = ASPECT_PARTS[self.aspect_ratio]
        pip_height = self.pip_width * width / height * 9 / 16
        if self.pip_x + self.pip_width > 1.000001 or self.pip_y + pip_height > 1.000001:
            raise ValueError("Posisi PiP harus berada di dalam frame")
        return self


class Timing(Body):
    start_ms: Millis
    end_ms: Millis

    @model_validator(mode="after")
    def ordered(self):
        if self.end_ms <= self.start_ms:
            raise ValueError("Waktu akhir harus lebih besar daripada waktu mulai")
        return self


class RemoteSelection(Timing):
    url: str = Field(min_length=1, max_length=8192)

    @field_validator("url")
    @classmethod
    def direct_url(cls, value):
        value = value.strip()
        media_url(value)
        return value


class ProjectInput(Body):
    title: str = Field(default="Proyek tanpa judul", min_length=1, max_length=120)
    youtube_url: str | None = Field(default=None, max_length=2048)
    remote: RemoteSelection | None = None

    @model_validator(mode="after")
    def single_source(self):
        if self.youtube_url and self.remote:
            raise ValueError("Pilih tautan YouTube atau URL file MP4 untuk satu proyek.")
        return self


class Cue(Timing):
    text: str = Field(min_length=1, max_length=1000)


class CaptionPlacement(Body):
    x: Unit
    y: Unit


class CaptionStyle(Body):
    size: int = Field(default=48, ge=26, le=80)
    color: Literal["white", "yellow"] = "white"
    position: Literal["bottom", "middle", "top"] = "bottom"
    background: bool = False
    bold: bool = False
    placement: CaptionPlacement | None = None


class Watermark(Body):
    text: str = Field(max_length=40)
    position: Literal["top-left", "top-right"] = "top-right"

    @field_validator("text")
    @classmethod
    def single_line(cls, value):
        return " ".join(value.split())


class SpeakerLocation(Body):
    x: Unit
    y: Unit


class SpeakerFrame(Body):
    at_ms: Millis
    point: SpeakerLocation | None


class SpeakerPoint(SpeakerLocation):
    frame_ms: Millis | None = None
    adjustments: list[SpeakerFrame] = Field(default_factory=list, max_length=32)
    tracking: list[SpeakerFrame] = Field(default_factory=list, max_length=1500)

    @model_validator(mode="after")
    def ordered_frames(self):
        for frames in (self.adjustments, self.tracking):
            if any(a.at_ms >= b.at_ms for a, b in zip(frames, frames[1:])):
                raise ValueError("Titik posisi pembicara harus urut dan unik")
        if any(frame.point is None for frame in self.adjustments):
            raise ValueError("Posisi koreksi wajah harus diisi")
        return self


class SpeakerBubble(Body):
    size: float = Field(default=.32, ge=.08, le=.64)
    x: Unit | None = None
    y: Unit | None = None


class SpeakerCut(Body):
    at_ms: Millis
    person: Annotated[int, Field(ge=0, le=5, strict=True)] | None


class SpeakerStyle(Body):
    enabled: bool = True
    people: list[SpeakerPoint] = Field(default_factory=list, max_length=6)
    size: float = Field(default=0.30, ge=0.10, le=0.48)
    cuts: list[SpeakerCut] = Field(default_factory=list, max_length=600)
    locked_person: Annotated[int, Field(ge=0, le=5, strict=True)] | None = None
    bubble: SpeakerBubble = Field(default_factory=SpeakerBubble)

    @model_validator(mode="after")
    def validate_cuts(self):
        if self.locked_person is not None and self.locked_person >= len(self.people):
            raise ValueError("Pembicara yang dikunci belum ditandai")
        if any(cut.person is not None and cut.person >= len(self.people) for cut in self.cuts):
            raise ValueError("Pembicara belum ditandai")
        if any(a.at_ms >= b.at_ms for a, b in zip(self.cuts, self.cuts[1:])):
            raise ValueError("Titik sorotan harus urut dan unik")
        return self


class RankingTitle(Body):
    title: str = Field(min_length=1, max_length=68)

    @field_validator("title", mode="before")
    @classmethod
    def normalize_title(cls, value):
        return " ".join(value.split()) if isinstance(value, str) else value


class RankingStyle(RankingTitle):
    rank: int = Field(default=1, ge=1, le=5, strict=True)
    total: int = Field(default=5, ge=1, le=5, strict=True)
    label: str = Field(default="", max_length=40)

    @model_validator(mode="after")
    def rank_in_list(self):
        if self.rank > self.total:
            raise ValueError("Nomor momen harus berada di dalam daftar ranking")
        return self


class ClipInput(Timing):
    title: str = Field(min_length=1, max_length=120)
    composition: Composition = Field(default_factory=Composition)
    tracks: dict[Track, Annotated[list[Cue], Field(max_length=1000)]] = Field(default_factory=dict)
    track: Track = "original"
    style: CaptionStyle = Field(default_factory=CaptionStyle)
    watermark: Watermark | None = None
    speaker: SpeakerStyle | None = None
    ranking: RankingStyle | None = None


class ClipUpdate(ClipInput):
    revision: int = Field(ge=0)


class ClipOrder(Body):
    clip_ids: list[str] = Field(max_length=500)


class TranslationInput(Body):
    source: Literal["id", "en"]
    target: Literal["id", "en"]
    replace: bool = False

    @model_validator(mode="after")
    def unique_pair(self):
        if self.source == self.target:
            raise ValueError("Pilih dua bahasa yang berbeda")
        return self


class RenderInput(Body):
    clip_ids: list[str] = Field(min_length=1, max_length=50)
    resolution: Literal[720, 1080] = 1080
    aspect_ratio: AspectRatio | None = None
    burn: bool = True
    srt: bool = True
    ranking: RankingTitle | None = None

    @model_validator(mode="after")
    def unique_clips(self):
        if len(set(self.clip_ids)) != len(self.clip_ids):
            raise ValueError("Klip yang sama tidak dapat dipilih dua kali")
        if self.ranking and len(self.clip_ids) > 5:
            raise ValueError("Pilih maksimal lima klip untuk Ranking Top 5")
        return self

