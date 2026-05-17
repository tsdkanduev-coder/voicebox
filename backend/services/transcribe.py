"""
STT (Speech-to-Text) module - delegates to backend abstraction layer.
"""

from typing import Optional
from ..backends import get_stt_backend, STTBackend


def get_whisper_model() -> STTBackend:
    """
    Get STT backend instance (MLX or PyTorch based on platform).
    
    Returns:
        STT backend instance
    """
    return get_stt_backend()


def unload_whisper_model():
    """Unload Whisper model to free memory."""
    backend = get_stt_backend()
    backend.unload_model()


def is_sber_salute_model(model: str | None) -> bool:
    """Return whether a requested STT model name means Sber SaluteSpeech."""
    return (model or "").strip().lower() in {"sber", "salute", "sber_salute"}


def get_sber_salute_model() -> STTBackend:
    """Get the Sber SaluteSpeech STT backend."""
    from ..backends.sber_salute_backend import SberSaluteSTTBackend

    return SberSaluteSTTBackend()


async def transcribe_audio_file(
    audio_path: str,
    language: str | None = None,
    model: str | None = None,
) -> tuple[str, str]:
    """Transcribe audio using Whisper or Sber SaluteSpeech.

    Returns:
        Tuple of (transcript, resolved_model_name).
    """
    if is_sber_salute_model(model):
        backend = get_sber_salute_model()
        transcript = await backend.transcribe(audio_path, language, "sber_salute")
        return transcript, "sber_salute"

    whisper = get_whisper_model()
    resolved_model = model or whisper.model_size
    transcript = await whisper.transcribe(audio_path, language, resolved_model)
    return transcript, resolved_model
