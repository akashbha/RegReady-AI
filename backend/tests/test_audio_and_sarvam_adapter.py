"""Contract and failure tests for audio validation, ephemeral storage, and SarvamSpeechAdapter."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import math
import struct
import wave
from pathlib import Path

import av
import httpx
import numpy as np
import pytest
from pydantic import SecretStr

from app.adapters.base import ProviderState
from app.adapters.speech_adapter import SarvamSpeechAdapter
from app.core.config import Settings
from app.core.exceptions import (
    DomainValidationError,
    ExternalProviderError,
    InvalidUploadError,
    ProviderUnconfiguredError,
)
from app.modules.vaani_engine.audio import (
    ephemeral_audio_file,
    ffmpeg_available,
    validate_audio_upload,
)


def _make_wav_bytes(
    *,
    duration_seconds: float = 0.6,
    sample_rate: int = 16000,
    amplitude: int = 4000,
    sampwidth: int = 2,
) -> bytes:
    """Create valid deterministic PCM WAV bytes."""
    nframes = int(sample_rate * duration_seconds)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(sampwidth)
        wf.setframerate(sample_rate)
        if sampwidth == 2:
            frames = struct.pack(
                f"<{nframes}h",
                *[
                    int(amplitude * math.sin(2.0 * math.pi * 440.0 * idx / sample_rate))
                    for idx in range(nframes)
                ],
            )
        else:
            frames = struct.pack(
                f"{nframes}B",
                *[
                    max(0, min(255, int(128 + (amplitude / 256) * math.sin(idx * 0.15))))
                    for idx in range(nframes)
                ],
            )
        wf.writeframes(frames)
    return buf.getvalue()


def _make_encoded_audio_bytes(
    fmt: str,
    *,
    duration_seconds: float = 0.8,
    amplitude: float = 0.35,
) -> bytes:
    """Encode genuine compressed WebM/OGG/MP3/MP4 audio streams via PyAV."""
    codec_map = {
        "webm": ("libopus", 48000),
        "ogg": ("libopus", 48000),
        "mp3": ("libmp3lame", 16000),
        "mp4": ("aac", 16000),
    }
    codec_name, rate = codec_map[fmt]
    n_samples = int(rate * duration_seconds)
    t = np.arange(n_samples, dtype=np.float32) / float(rate)
    mono = (amplitude * np.sin(2.0 * np.pi * 440.0 * t)).astype(np.float32)

    buf = io.BytesIO()
    with av.open(buf, mode="w", format=fmt) as container:
        stream = container.add_stream(codec_name, rate=rate)
        stream.layout = "mono"
        frame_size = stream.codec_context.frame_size or 960
        for start in range(0, n_samples, frame_size):
            chunk = mono[start : start + frame_size]
            if chunk.size < frame_size:
                chunk = np.pad(chunk, (0, frame_size - chunk.size))
            frame = av.AudioFrame.from_ndarray(
                chunk.reshape(1, -1),
                format="fltp",
                layout="mono",
            )
            frame.sample_rate = rate
            for pkt in stream.encode(frame):
                container.mux(pkt)
        for pkt in stream.encode(None):
            container.mux(pkt)
    return buf.getvalue()


def _test_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "_env_file": None,
        "app_env": "test",
        "sarvam_api_key": SecretStr("sk_secret_test_value_12345"),
        "sarvam_stt_model": "saaras:v4",
        "sarvam_tts_model": "bulbul:v4-flash",
        "sarvam_max_retries": 2,
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


def test_validate_audio_upload_accepts_valid_formats() -> None:
    settings = _test_settings()
    wav = _make_wav_bytes(duration_seconds=0.8)
    wav_info = validate_audio_upload(
        filename="../nested/clip.wav",
        mime_type="audio/wav",
        content=wav,
        settings=settings,
    )
    assert wav_info.safe_filename == "clip.wav"
    assert wav_info.format_name == "wav"
    assert wav_info.sample_rate_hz == 16000
    assert wav_info.duration_seconds == pytest.approx(0.8, abs=0.02)
    assert wav_info.rms_energy is not None and wav_info.rms_energy > 0.01
    assert wav_info.decoder_backend == "wave_pcm"
    assert ffmpeg_available() is True

    webm_bytes = _make_encoded_audio_bytes("webm", duration_seconds=0.8, amplitude=0.35)
    webm_info = validate_audio_upload(
        filename="voice.webm",
        mime_type="audio/webm;codecs=opus",
        content=webm_bytes,
        settings=settings,
    )
    assert webm_info.normalized_mime == "audio/webm"
    assert webm_info.format_name == "webm"
    assert webm_info.decoder_backend == "pyav_ffmpeg"
    assert webm_info.duration_seconds == pytest.approx(0.8, abs=0.15)
    assert webm_info.rms_energy is not None and webm_info.rms_energy > 0.01

    ogg_bytes = _make_encoded_audio_bytes("ogg", duration_seconds=0.8, amplitude=0.35)
    ogg_info = validate_audio_upload(
        filename="voice.ogg",
        mime_type="audio/ogg",
        content=ogg_bytes,
        settings=settings,
    )
    assert ogg_info.format_name == "ogg"
    assert ogg_info.decoder_backend == "pyav_ffmpeg"
    assert ogg_info.duration_seconds == pytest.approx(0.8, abs=0.15)

    mp3_bytes = _make_encoded_audio_bytes("mp3", duration_seconds=0.8, amplitude=0.35)
    mp3_info = validate_audio_upload(
        filename="voice.mp3",
        mime_type="audio/mpeg",
        content=mp3_bytes,
        settings=settings,
    )
    assert mp3_info.format_name == "mp3"
    assert mp3_info.decoder_backend == "pyav_ffmpeg"
    assert mp3_info.duration_seconds == pytest.approx(0.8, abs=0.15)

    mp4_bytes = _make_encoded_audio_bytes("mp4", duration_seconds=0.8, amplitude=0.35)
    mp4_info = validate_audio_upload(
        filename="voice.m4a",
        mime_type="audio/mp4",
        content=mp4_bytes,
        settings=settings,
    )
    assert mp4_info.format_name == "mp4"
    assert mp4_info.decoder_backend == "pyav_ffmpeg"
    assert mp4_info.duration_seconds == pytest.approx(0.8, abs=0.25)


def test_validate_audio_upload_rejects_empty_silence_spoofed_and_oob() -> None:
    settings = _test_settings(max_audio_bytes=200_000, max_audio_duration_seconds=5.0)

    with pytest.raises(InvalidUploadError, match="empty"):
        validate_audio_upload(
            filename="empty.wav",
            mime_type="audio/wav",
            content=b"",
            settings=settings,
        )

    silent_wav = _make_wav_bytes(duration_seconds=0.8, amplitude=0)
    with pytest.raises(InvalidUploadError, match="silent"):
        validate_audio_upload(
            filename="silent.wav",
            mime_type="audio/wav",
            content=silent_wav,
            settings=settings,
        )

    short_wav = _make_wav_bytes(duration_seconds=0.1, amplitude=5000)
    with pytest.raises(InvalidUploadError, match="too short"):
        validate_audio_upload(
            filename="short.wav",
            mime_type="audio/wav",
            content=short_wav,
            settings=settings,
        )

    long_wav = _make_wav_bytes(duration_seconds=5.5, amplitude=3000)
    with pytest.raises(InvalidUploadError, match="exceeds"):
        validate_audio_upload(
            filename="long.wav",
            mime_type="audio/wav",
            content=long_wav,
            settings=settings,
        )

    with pytest.raises(InvalidUploadError, match="Unsupported audio MIME"):
        validate_audio_upload(
            filename="bad.exe",
            mime_type="application/octet-stream",
            content=b"MZ" + b"\x00" * 400,
            settings=settings,
        )

    with pytest.raises(InvalidUploadError, match="signature does not match"):
        validate_audio_upload(
            filename="fake.wav",
            mime_type="audio/wav",
            content=b"NOT_A_WAV" + b"\x00" * 400,
            settings=settings,
        )

    with pytest.raises(InvalidUploadError, match="exceeds maximum"):
        validate_audio_upload(
            filename="huge.webm",
            mime_type="audio/webm",
            content=b"\x1a\x45\xdf\xa3" + b"\x00" * 200_005,
            settings=settings,
        )

    # Decoded non-WAV compressed silence & fake stub headers must also be rejected
    silent_webm = _make_encoded_audio_bytes("webm", duration_seconds=0.8, amplitude=0.0)
    with pytest.raises(InvalidUploadError, match="silent"):
        validate_audio_upload(
            filename="silent.webm",
            mime_type="audio/webm",
            content=silent_webm,
            settings=settings,
        )

    silent_mp3 = _make_encoded_audio_bytes("mp3", duration_seconds=0.8, amplitude=0.0)
    with pytest.raises(InvalidUploadError, match="silent"):
        validate_audio_upload(
            filename="silent.mp3",
            mime_type="audio/mpeg",
            content=silent_mp3,
            settings=settings,
        )

    corrupt_ogg = b"OggS" + b"\x00" * 300
    with pytest.raises(InvalidUploadError):
        validate_audio_upload(
            filename="fake.ogg",
            mime_type="audio/ogg",
            content=corrupt_ogg,
            settings=settings,
        )

    short_ogg = _make_encoded_audio_bytes("ogg", duration_seconds=0.1, amplitude=0.35)
    with pytest.raises(InvalidUploadError, match="too short"):
        validate_audio_upload(
            filename="short.ogg",
            mime_type="audio/ogg",
            content=short_ogg,
            settings=settings,
        )


def test_ephemeral_audio_file_cleans_up_even_on_exception() -> None:
    captured_path: Path | None = None
    wav = _make_wav_bytes(duration_seconds=0.5)
    with pytest.raises(RuntimeError, match="boom"):
        with ephemeral_audio_file(wav, suffix=".wav") as tmp_path:
            captured_path = tmp_path
            assert tmp_path.exists()
            assert tmp_path.read_bytes() == wav
            raise RuntimeError("boom")

    assert captured_path is not None
    assert not captured_path.exists()
    assert not captured_path.parent.exists()


@pytest.mark.asyncio
async def test_sarvam_missing_credentials_raises_and_reports_unconfigured() -> None:
    settings = _test_settings(sarvam_api_key=None)
    adapter = SarvamSpeechAdapter(settings)
    status = adapter.get_detailed_provider_status()
    assert status.status == ProviderState.UNCONFIGURED

    with pytest.raises(ProviderUnconfiguredError):
        await adapter.transcribe(_make_wav_bytes(), "en-IN")
    with pytest.raises(ProviderUnconfiguredError):
        await adapter.synthesize("Hello.", "en-IN")


@pytest.mark.asyncio
async def test_sarvam_stt_and_tts_contract_and_speaker_compatibility() -> None:
    wav_sample = _make_wav_bytes(duration_seconds=0.5)
    recorded_headers: list[tuple[str, str]] = []
    recorded_urls: list[str] = []
    recorded_bodies: list[bytes] = []

    def handler(request: httpx.Request) -> httpx.Response:
        recorded_urls.append(str(request.url))
        recorded_headers.append(
            ("api-subscription-key", request.headers.get("api-subscription-key", ""))
        )
        recorded_bodies.append(request.content)
        if request.url.path == "/speech-to-text":
            body_text = request.content.decode("utf-8", errors="ignore")
            assert '"annual_turnover_inr"' in body_text
            assert 'name="model"' in body_text
            return httpx.Response(
                200,
                json={
                    "request_id": "req_stt_01",
                    "transcript": "Our annual turnover is 42 lakh rupees.",
                    "language_code": "en-IN",
                    "language_probability": 0.94,
                },
            )
        if request.url.path == "/text-to-speech":
            payload = json.loads(request.content.decode("utf-8"))
            assert payload["model"] == "bulbul:v4-flash"
            assert payload["speaker"] in {
                "simran_en_customer",
                "kavya_hi_conversational",
                "shubh_enhi_ads",
            }
            return httpx.Response(
                200,
                json={
                    "request_id": "req_tts_01",
                    "audios": [base64.b64encode(wav_sample).decode("ascii")],
                },
            )
        return httpx.Response(404)

    settings = _test_settings()
    adapter = SarvamSpeechAdapter(
        settings,
        transport=httpx.MockTransport(handler),
        retry_base_delay=0.0,
    )
    assert adapter.get_detailed_provider_status().status == ProviderState.CONFIGURED_UNVERIFIED

    stt_res = await adapter.transcribe(
        wav_sample,
        "unknown",
        mode="codemix",
        keyterms=["annual_turnover_inr", "employee_count"],
    )
    assert stt_res.transcript == "Our annual turnover is 42 lakh rupees."
    assert stt_res.detected_language_code == "en-IN"
    assert stt_res.language_detection_probability == pytest.approx(0.94)
    assert stt_res.request_id == "req_stt_01"
    assert adapter.get_detailed_provider_status().status == ProviderState.REACHABLE

    tts_hi = await adapter.synthesize("कृपया पुष्टि करें", "hi-IN")
    assert tts_hi.speaker == "kavya_hi_conversational"
    assert tts_hi.audio_bytes == wav_sample
    assert tts_hi.mime_type == "audio/wav"

    # Incompatible v3 speaker rejected before network call
    with pytest.raises(DomainValidationError, match="incompatible"):
        await adapter.synthesize("Hello", "en-IN", speaker="simran")

    with pytest.raises(DomainValidationError, match="concrete supported language"):
        await adapter.synthesize("Hello", "unknown")


@pytest.mark.asyncio
async def test_sarvam_retries_rate_limit_timeout_cancellation_and_redacts_secrets() -> None:
    attempts = 0
    wav_sample = _make_wav_bytes(duration_seconds=0.5)

    def flaky_handler(_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, text="rate limit sk_secret_test_value_12345")
        return httpx.Response(
            200,
            json={
                "request_id": "req_retry_ok",
                "transcript": "Eight employees.",
                "language_code": "en-IN",
            },
        )

    settings = _test_settings(sarvam_max_retries=1)
    adapter = SarvamSpeechAdapter(
        settings,
        transport=httpx.MockTransport(flaky_handler),
        retry_base_delay=0.001,
    )
    res = await adapter.transcribe(wav_sample, "en-IN")
    assert attempts == 2
    assert res.transcript == "Eight employees."

    # Exhausted 429 + secret redaction check
    def always_401(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="bad key sk_secret_test_value_12345")

    fail_adapter = SarvamSpeechAdapter(
        settings,
        transport=httpx.MockTransport(always_401),
        retry_base_delay=0.001,
    )
    with pytest.raises(ExternalProviderError) as exc_info:
        await fail_adapter.transcribe(wav_sample, "en-IN")
    assert "sk_secret_test_value_12345" not in exc_info.value.message
    assert fail_adapter.get_detailed_provider_status().status == ProviderState.FAILING

    # Timeout raises ExternalProviderError(status_code=504)
    def timeout_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    timeout_adapter = SarvamSpeechAdapter(
        _test_settings(sarvam_max_retries=0),
        transport=httpx.MockTransport(timeout_handler),
        retry_base_delay=0.0,
    )
    with pytest.raises(ExternalProviderError) as timeout_exc:
        await timeout_adapter.synthesize("Hello.", "en-IN")
    assert timeout_exc.value.status_code == 504

    # Cancellation propagates directly
    def cancel_handler(_request: httpx.Request) -> httpx.Response:
        raise asyncio.CancelledError()

    cancel_adapter = SarvamSpeechAdapter(
        _test_settings(sarvam_max_retries=0),
        transport=httpx.MockTransport(cancel_handler),
        retry_base_delay=0.0,
    )
    with pytest.raises(asyncio.CancelledError):
        await cancel_adapter.transcribe(wav_sample, "en-IN")
