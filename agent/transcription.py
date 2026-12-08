"""Darja voice-note transcription through Groq Whisper.

The dashboard microphone and the n8n/Telegram voice-note webhook both send an
audio file to ``POST /api/v1/darja-intent/``; this module turns it into the text
transcript the LangGraph agent already knows how to analyse.
"""
from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)

MAX_AUDIO_BYTES = 25 * 1024 * 1024  # Groq Whisper hard limit


class TranscriptionError(RuntimeError):
    """Raised when the audio cannot be transcribed (missing key, bad file, ...)."""


def _api_key() -> str:
    key = os.getenv("GROQ_API_KEY", "").strip()
    if not key or "your_" in key:
        raise TranscriptionError(
            "GROQ_API_KEY is not configured: voice transcription is unavailable."
        )
    return key


def transcribe_darja(data: bytes, filename: str = "voice.wav", language: str = "ar") -> str:
    """Transcribe a Tunisian Darja voice note and return the plain-text transcript."""
    if not data:
        raise TranscriptionError("Empty audio payload.")
    if len(data) > MAX_AUDIO_BYTES:
        raise TranscriptionError("Audio file exceeds the 25 MB Whisper limit.")

    from groq import Groq  # imported lazily so the API can run without the SDK

    client = Groq(api_key=_api_key())
    try:
        result = client.audio.transcriptions.create(
            file=(filename or "voice.wav", data),
            model=os.getenv("GROQ_WHISPER_MODEL", "whisper-large-v3"),
            language=language,
            response_format="text",
            temperature=0,
        )
    except Exception as exc:  # network, quota, unsupported format...
        logger.warning("Groq Whisper transcription failed: %s", exc)
        raise TranscriptionError(f"Groq Whisper transcription failed: {exc}") from exc

    text = result if isinstance(result, str) else getattr(result, "text", "")
    return (text or "").strip()
