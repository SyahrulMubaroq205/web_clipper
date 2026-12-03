import subprocess

from .config import Settings


def check():
    settings = Settings.load()
    try:
        capabilities = [subprocess.check_output([settings.ffmpeg, "-hide_banner", switch], text=True, errors="replace")
                        for switch in ("-encoders", "-filters")]
        subprocess.run([settings.ffprobe, "-version"], capture_output=True, check=True)
    except (OSError, subprocess.SubprocessError) as error:
        raise SystemExit("FFmpeg atau ffprobe belum ditemukan. Instal Gyan.FFmpeg atau atur CLIPPER_FFMPEG dan CLIPPER_FFPROBE.") from error
    if "libx264" not in capabilities[0] or "subtitles " not in capabilities[1]:
        raise SystemExit("Gunakan FFmpeg dengan libx264 dan filter subtitles/libass.")


if __name__ == "__main__":
    check()

