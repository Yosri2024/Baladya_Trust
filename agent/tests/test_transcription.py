import pytest

from agent import transcription


class _FakeTranscriptions:
    def __init__(self, text: str):
        self.text = text
        self.kwargs = {}

    def create(self, **kwargs):
        self.kwargs = kwargs
        return self.text


def test_transcribe_darja_uses_groq_whisper(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test")
    transcriptions = _FakeTranscriptions("  khlass tranche SIM-0002  ")

    class FakeClient:
        def __init__(self, api_key):
            self.api_key = api_key
            self.audio = type("Audio", (), {"transcriptions": transcriptions})()

    monkeypatch.setattr("groq.Groq", FakeClient)

    out = transcription.transcribe_darja(b"RIFF-fake-wav", "note.wav")

    assert out == "khlass tranche SIM-0002"
    assert transcriptions.kwargs["model"] == "whisper-large-v3"
    assert transcriptions.kwargs["language"] == "ar"
    assert transcriptions.kwargs["file"] == ("note.wav", b"RIFF-fake-wav")


def test_transcribe_without_api_key_is_explicit(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(transcription.TranscriptionError, match="GROQ_API_KEY"):
        transcription.transcribe_darja(b"RIFF-fake-wav", "note.wav")


def test_transcribe_rejects_empty_payload(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test")
    with pytest.raises(transcription.TranscriptionError, match="Empty"):
        transcription.transcribe_darja(b"", "note.wav")
