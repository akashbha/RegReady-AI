"""Audio byte validation, duration/silence checks, and ephemeral temp cleanup."""

from __future__ import annotations

import io
import math
import shutil
import struct
import tempfile
import wave
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import av
from pydantic import BaseModel

from app.core.config import Settings
from app.core.exceptions import InvalidUploadError

SUPPORTED_AUDIO_MIMES: dict[str, str] = {
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/wave": "wav",
    "audio/vnd.wave": "wav",
    "audio/webm": "webm",
    "audio/ogg": "ogg",
    "audio/opus": "ogg",
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/mp4": "mp4",
    "audio/m4a": "mp4",
    "audio/x-m4a": "mp4",
}


class ValidatedAudioInfo(BaseModel):
    """Validated metadata for an uploaded turn-based audio recording."""

    safe_filename: str
    normalized_mime: str
    format_name: str
    byte_length: int
    duration_seconds: float | None = None
    sample_rate_hz: int | None = None
    channels: int | None = None
    rms_energy: float | None = None
    decoder_backend: str | None = None


def get_ffmpeg_path() -> str | None:
    """Resolve FFmpeg executable from PATH or bundled imageio-ffmpeg package."""
    sys_ffmpeg = shutil.which("ffmpeg")
    if sys_ffmpeg:
        return sys_ffmpeg
    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).is_file():
            return exe
    except Exception:
        return None
    return None


def ffmpeg_available() -> bool:
    """Return True if an FFmpeg binary is available via PATH or verified wheel bundle."""
    return get_ffmpeg_path() is not None


def _matches_audio_magic_bytes(fmt: str, content: bytes) -> bool:
    if fmt == "wav":
        return len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WAVE"
    if fmt == "webm":
        return len(content) >= 4 and content[:4] == b"\x1a\x45\xdf\xa3"
    if fmt == "ogg":
        return len(content) >= 4 and content[:4] == b"OggS"
    if fmt == "mp3":
        if len(content) < 3:
            return False
        if content[:3] == b"ID3":
            return True
        return content[0] == 0xFF and (content[1] & 0xE0) == 0xE0
    if fmt == "mp4":
        return len(content) >= 12 and content[4:8] == b"ftyp"
    return False


def _inspect_wav_pcm(
    content: bytes,
    *,
    min_duration: float,
    max_duration: float,
    silence_rms_threshold: float,
) -> tuple[float, int, int, float]:
    """Parse WAV header, duration, and normalized RMS amplitude; reject silent/out-of-bounds WAV."""
    try:
        with wave.open(io.BytesIO(content), "rb") as wf:
            channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            framerate = wf.getframerate()
            nframes = wf.getnframes()
            raw_frames = wf.readframes(nframes)
    except wave.Error as exc:
        raise InvalidUploadError(f"Malformed WAV audio payload: {exc}") from exc

    if channels < 1 or framerate < 8000:
        raise InvalidUploadError("Unsupported WAV channel count or sample rate (< 8000 Hz).")
    if sampwidth not in {1, 2}:
        raise InvalidUploadError(
            f"Unsupported WAV sample width ({sampwidth * 8}-bit); expected 8-bit or 16-bit PCM."
        )

    duration = nframes / float(framerate)
    if duration < min_duration:
        raise InvalidUploadError(
            f"Recording is too short ({duration:.2f}s); minimum is {min_duration:.2f}s."
        )
    if duration > max_duration:
        raise InvalidUploadError(
            f"Recording exceeds {max_duration:.1f}s turn-based limit ({duration:.2f}s)."
        )

    # Compute normalized RMS in [0.0, 1.0] without deprecated stdlib audioop
    if sampwidth == 2:
        sample_count = len(raw_frames) // 2
        if sample_count == 0:
            raise InvalidUploadError("Recording contains zero audio samples.")
        samples = struct.unpack(f"<{sample_count}h", raw_frames[: sample_count * 2])
        mean_sq = sum((s / 32768.0) ** 2 for s in samples) / sample_count
    else:
        sample_count = len(raw_frames)
        if sample_count == 0:
            raise InvalidUploadError("Recording contains zero audio samples.")
        samples = struct.unpack(f"{sample_count}B", raw_frames)
        mean_sq = sum(((s - 128) / 128.0) ** 2 for s in samples) / sample_count

    rms = math.sqrt(mean_sq)
    if rms < silence_rms_threshold:
        raise InvalidUploadError(
            "Recording appears silent or has no audible signal. "
            "Check your microphone or use text fallback."
        )

    return round(duration, 3), framerate, channels, round(rms, 6)


def _inspect_compressed_with_pyav(
    content: bytes,
    *,
    fmt: str,
    min_duration: float,
    max_duration: float,
    silence_rms_threshold: float,
) -> tuple[float, int, int, float]:
    """Decode WebM/OGG/MP3/MP4 via PyAV (libav/FFmpeg) to inspect duration, PCM & silence."""
    pyav_fmt = {"webm": "webm", "ogg": "ogg", "mp3": "mp3", "mp4": "mp4"}.get(fmt, fmt)
    try:
        container = av.open(io.BytesIO(content), format=pyav_fmt)
    except Exception as exc:
        raise InvalidUploadError(f"Malformed compressed audio ({fmt}): {exc}") from exc

    try:
        if not container.streams.audio:
            raise InvalidUploadError(f"Uploaded '{fmt}' container contains no audio stream.")
        stream = container.streams.audio[0]
        sample_rate = int(stream.rate or 0)
        channels = int(stream.channels or 0)
        if channels < 1 or (sample_rate and sample_rate < 8000):
            raise InvalidUploadError(
                f"Unsupported audio stream properties ({channels} ch, {sample_rate} Hz)."
            )

        resampler = av.AudioResampler(format="flt", layout="mono", rate=16000)
        sum_sq = 0.0
        total_samples = 0

        for frame in container.decode(audio=0):
            for resampled in resampler.resample(frame):
                arr = resampled.to_ndarray()
                sum_sq += float((arr * arr).sum())
                total_samples += int(arr.size)
        for resampled in resampler.resample(None):
            arr = resampled.to_ndarray()
            sum_sq += float((arr * arr).sum())
            total_samples += int(arr.size)
    except InvalidUploadError:
        raise
    except Exception as exc:
        raise InvalidUploadError(f"Unable to decode '{fmt}' audio frames: {exc}") from exc
    finally:
        container.close()

    if total_samples == 0:
        raise InvalidUploadError("Recording contains zero decodable audio samples.")

    duration = total_samples / 16000.0
    if duration < min_duration:
        raise InvalidUploadError(
            f"Recording is too short ({duration:.2f}s); minimum is {min_duration:.2f}s."
        )
    if duration > max_duration:
        raise InvalidUploadError(
            f"Recording exceeds {max_duration:.1f}s turn-based limit ({duration:.2f}s)."
        )

    rms = math.sqrt(sum_sq / total_samples)
    if rms < silence_rms_threshold:
        raise InvalidUploadError(
            "Recording appears silent or has no audible signal. "
            "Check your microphone or use text fallback."
        )

    return round(duration, 3), sample_rate or 16000, channels, round(rms, 6)


def validate_audio_upload(
    *,
    filename: str,
    mime_type: str,
    content: bytes,
    settings: Settings,
    declared_duration_seconds: float | None = None,
) -> ValidatedAudioInfo:
    """Validate audio bytes, MIME type, magic signature, duration bounds, and silence."""
    clean_name = Path(filename or "recording.wav").name.strip()
    if not clean_name or clean_name in {".", ".."}:
        raise InvalidUploadError("Audio filename is invalid.")

    if not content:
        raise InvalidUploadError("Audio recording is empty (0 bytes).")

    if len(content) > settings.max_audio_bytes:
        raise InvalidUploadError(
            f"Audio recording exceeds maximum turn size ({settings.max_audio_bytes} bytes)."
        )

    base_mime = mime_type.split(";")[0].strip().lower()
    fmt = SUPPORTED_AUDIO_MIMES.get(base_mime)
    if fmt is None:
        raise InvalidUploadError(
            f"Unsupported audio MIME type '{mime_type}'. "
            "Supported formats: WAV, WebM, OGG, MP3, MP4/M4A."
        )

    if not _matches_audio_magic_bytes(fmt, content):
        raise InvalidUploadError(
            f"Audio file signature does not match declared format '{base_mime}'."
        )

    duration = declared_duration_seconds
    sample_rate: int | None = None
    channels: int | None = None
    rms: float | None = None

    decoder_backend: str | None = None
    if fmt == "wav":
        duration, sample_rate, channels, rms = _inspect_wav_pcm(
            content,
            min_duration=settings.min_audio_duration_seconds,
            max_duration=settings.max_audio_duration_seconds,
            silence_rms_threshold=settings.silence_rms_threshold,
        )
        decoder_backend = "wave_pcm"
    else:
        if len(content) < 64:
            raise InvalidUploadError(
                "Compressed audio recording is too short or empty to contain speech."
            )
        duration, sample_rate, channels, rms = _inspect_compressed_with_pyav(
            content,
            fmt=fmt,
            min_duration=settings.min_audio_duration_seconds,
            max_duration=settings.max_audio_duration_seconds,
            silence_rms_threshold=settings.silence_rms_threshold,
        )
        decoder_backend = "pyav_ffmpeg"

    return ValidatedAudioInfo(
        safe_filename=clean_name,
        normalized_mime=base_mime,
        format_name=fmt,
        byte_length=len(content),
        duration_seconds=duration,
        sample_rate_hz=sample_rate,
        channels=channels,
        rms_energy=rms,
        decoder_backend=decoder_backend,
    )


@contextmanager
def ephemeral_audio_file(audio_bytes: bytes, suffix: str = ".wav") -> Iterator[Path]:
    """Write temporary audio only for duration of processing and guarantee immediate cleanup."""
    with tempfile.TemporaryDirectory(prefix="regready_audio_") as tmp_dir:
        path = Path(tmp_dir) / f"turn_audio{suffix}"
        path.write_bytes(audio_bytes)
        yield path
