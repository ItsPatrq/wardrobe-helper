"""Transcribing what is said in a post's video, locally.

Creators often name the brand and model of what they wear in a reel. When a link import
finds a video, the look's processing downloads it, extracts the audio with ffmpeg and
transcribes it on this machine with faster-whisper; the text then goes to the outfit
analysis and the product searches next to the caption.

Optional: needs ``uv sync --extra transcribe`` (faster-whisper) and ffmpeg on the PATH.
Without them, looks are processed as before.
"""

import logging
import shutil
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path

import httpx

from wardrobe.config import get_settings

logger = logging.getLogger(__name__)

MAX_VIDEO_BYTES = 200_000_000
SAMPLE_RATE = 16_000
TRANSCRIPT_CHARS = 4000


class TranscriptionError(RuntimeError):
    pass


def available() -> bool:
    """faster-whisper is installed and ffmpeg is on the PATH."""
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        return False
    return shutil.which("ffmpeg") is not None


@lru_cache(maxsize=1)
def model():
    from faster_whisper import WhisperModel

    return WhisperModel(get_settings().whisper_model, device="cpu", compute_type="int8")


def download(url: str, folder: Path) -> Path:
    path = folder / "video"
    size = 0
    try:
        with httpx.stream("GET", url, timeout=60, follow_redirects=True) as response:
            response.raise_for_status()
            with path.open("wb") as file:
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > MAX_VIDEO_BYTES:
                        raise TranscriptionError("the video is too large")
                    file.write(chunk)
    except httpx.HTTPError as exc:
        raise TranscriptionError(f"could not download the video: {exc}") from exc
    return path


def audio_samples(video: Path):
    """The audio as 16 kHz mono float samples (decoded by ffmpeg)."""
    import numpy as np

    completed = subprocess.run(  # noqa: S603 - fixed executable, our own temp file
        ["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(video),
         "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "s16le", "-"],
        capture_output=True,
        timeout=600,
        check=False,
    )  # fmt: skip
    if completed.returncode != 0 or not completed.stdout:
        detail = completed.stderr.decode(errors="replace").strip()[:200]
        raise TranscriptionError(f"no audio in the video {detail}".strip())
    return np.frombuffer(completed.stdout, dtype=np.int16).astype(np.float32) / 32768.0


def transcribe_url(url: str) -> str:
    """Download the video at ``url`` and return what is said in it."""
    with tempfile.TemporaryDirectory(prefix="video-", dir=get_settings().data_dir) as folder:
        samples = audio_samples(download(url, Path(folder)))
    segments, _ = model().transcribe(samples, beam_size=5, vad_filter=True)
    text = " ".join(segment.text.strip() for segment in segments).strip()
    return text[:TRANSCRIPT_CHARS]
