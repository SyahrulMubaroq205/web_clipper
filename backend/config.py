import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parent.parent
LOCAL_ORIGINS = ("http://127.0.0.1:8000", "http://localhost:8000")


@dataclass(frozen=True)
class Settings:
    data: Path
    models: Path
    ffmpeg: str
    ffprobe: str
    upload_limit: int
    threads: int
    origins: tuple[str, ...]

    @classmethod
    def load(cls):
        data = Path(os.getenv("CLIPPER_DATA", ROOT / "data")).resolve()
        bin_dir = ROOT / ".tools" / "ffmpeg" / "bin"
        origins = list(LOCAL_ORIGINS)
        for raw in os.getenv("CLIPPER_ORIGINS", "").split(","):
            if not (origin := raw.strip().rstrip("/")):
                continue
            parts = urlsplit(origin)
            if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.path or parts.query or parts.fragment:
                raise ValueError(f"Origin Clipper tidak valid: {origin}")
            origins.append(origin)

        def executable(name: str) -> str:
            bundled = bin_dir / f"{name}.exe"
            return os.getenv(f"CLIPPER_{name.upper()}") or shutil.which(name) or (str(bundled) if bundled.exists() else name)

        return cls(
            data, Path(os.getenv("CLIPPER_MODELS", data / "models")).resolve(),
            executable("ffmpeg"), executable("ffprobe"),
            int(os.getenv("CLIPPER_UPLOAD_BYTES", str(8 * 1024**3))),
            max(1, int(os.getenv("CLIPPER_THREADS", str(min(os.cpu_count() or 2, 4))))),
            tuple(origins),
        )

    @property
    def database(self) -> Path:
        return self.data / "clipper.sqlite3"

    def prepare(self):
        for name in ("sources", "previews", "exports", "tmp"):
            self.path(name).mkdir(parents=True, exist_ok=True)
        self.models.mkdir(parents=True, exist_ok=True)

    def path(self, relative: str) -> Path:
        path = (self.data / relative).resolve()
        if not path.is_relative_to(self.data):
            raise ValueError("Lokasi file di luar penyimpanan Clipper")
        return path

