"""Sber SaluteSpeech cloud backend.

This adapter intentionally behaves like a preset-voice engine rather than a
cloning engine: SaluteSpeech hosts the voice catalog, while Voicebox stores the
selected voice id in a preset profile.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Optional

import httpx
import numpy as np

from .base import combine_voice_prompts as _combine_voice_prompts
from ..utils.audio import load_audio

logger = logging.getLogger(__name__)

DEFAULT_OAUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
DEFAULT_SYNTH_URL = "https://smartspeech.sber.ru/rest/v1/text:synthesize"
DEFAULT_RECOGNIZE_URL = "https://smartspeech.sber.ru/rest/v1/speech:recognize"
DEFAULT_TTS_VOICE = "May_24000"
DEFAULT_TTS_FORMAT = "opus"
DEFAULT_STT_MODEL = "general"
DEFAULT_USER_AGENT = "Voicebox GigaVoice"
SBER_SAMPLE_RATE = 24000

SBER_SALUTE_VOICES = [
    ("May_24000", "May", "female", "ru"),
    ("Bys_24000", "Bys", "male", "ru"),
    ("Nec_24000", "Nec", "male", "ru"),
    ("Ost_24000", "Ost", "male", "ru"),
    ("Pon_24000", "Pon", "female", "ru"),
    ("Kin_24000", "Kin", "female", "ru"),
    ("Kse_24000", "Kse", "female", "ru"),
    ("Erm-Lifelike_24000", "Erm Lifelike", "male", "ru"),
]

_tts_token = ""
_tts_token_scope = ""
_tts_token_expires_at = 0.0

_stt_token = ""
_stt_token_scope = ""
_stt_token_expires_at = 0.0


def _truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


def _verify_tls() -> bool:
    return not _truthy(os.getenv("SBER_SALUTE_INSECURE"))


def _timeout() -> float:
    try:
        return float(os.getenv("SBER_SALUTE_TIMEOUT", "60"))
    except ValueError:
        return 60.0


def _user_agent() -> str:
    return os.getenv("SBER_SALUTE_USER_AGENT", DEFAULT_USER_AGENT).strip() or DEFAULT_USER_AGENT


def _oauth_url() -> str:
    return os.getenv("SBER_SALUTE_OAUTH_URL", DEFAULT_OAUTH_URL).strip() or DEFAULT_OAUTH_URL


def _synth_url() -> str:
    return (
        os.getenv("SBER_SALUTE_TTS_SYNTH_URL", "").strip()
        or os.getenv("SBER_SALUTE_SYNTH_URL", DEFAULT_SYNTH_URL).strip()
        or DEFAULT_SYNTH_URL
    )


def _recognize_url() -> str:
    return os.getenv("SBER_SALUTE_RECOGNIZE_URL", DEFAULT_RECOGNIZE_URL).strip() or DEFAULT_RECOGNIZE_URL


def _scope_candidates() -> list[str]:
    scopes: list[str] = []
    for scope in (
        os.getenv("SBER_SALUTE_SCOPE", "").strip(),
        "SALUTE_SPEECH_CORP",
        "SALUTE_SPEECH_PERS",
    ):
        if scope and scope not in scopes:
            scopes.append(scope)
    return scopes


def _parse_token_payload(payload: dict[str, Any], now: float) -> tuple[str, float]:
    token = str(
        payload.get("access_token")
        or payload.get("token")
        or payload.get("tok")
        or ""
    ).strip()
    if not token:
        raise RuntimeError("Sber OAuth response has no access token")

    expires_at = (
        payload.get("expires_at")
        or payload.get("expiresAt")
        or payload.get("exp")
        or 0
    )
    try:
        expires_at_float = float(expires_at)
        if expires_at_float > 10_000_000_000:
            expires_at_float /= 1000.0
    except (TypeError, ValueError):
        expires_at_float = now + 1500

    return token, expires_at_float


def _access_token(*, purpose: str) -> str:
    """Return a cached SaluteSpeech bearer token for ``tts`` or ``stt``."""
    global _tts_token, _tts_token_scope, _tts_token_expires_at
    global _stt_token, _stt_token_scope, _stt_token_expires_at

    now = time.time()
    if purpose == "tts" and _tts_token and _tts_token_expires_at - 60 > now:
        return _tts_token
    if purpose == "stt" and _stt_token and _stt_token_expires_at - 60 > now:
        return _stt_token

    auth_key = ""
    if purpose == "tts":
        auth_key = os.getenv("SBER_SALUTE_TTS_AUTH_KEY", "").strip()
    auth_key = auth_key or os.getenv("SBER_SALUTE_AUTH_KEY", "").strip()
    if not auth_key:
        raise ValueError("SBER_SALUTE_AUTH_KEY is not set")

    last_error = ""
    for scope in _scope_candidates():
        with httpx.Client(timeout=_timeout(), verify=_verify_tls()) as client:
            response = client.post(
                _oauth_url(),
                data={"scope": scope},
                headers={
                    "Authorization": f"Basic {auth_key}",
                    "RqUID": str(uuid.uuid4()),
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Accept": "application/json",
                    "User-Agent": _user_agent(),
                },
            )

        if response.status_code < 400:
            try:
                payload = response.json()
            except ValueError as exc:
                raise RuntimeError(
                    f"Sber OAuth returned non-JSON response: {response.text[:120]}"
                ) from exc

            token, expires_at = _parse_token_payload(payload, now)
            if purpose == "tts":
                _tts_token = token
                _tts_token_scope = scope
                _tts_token_expires_at = expires_at
            else:
                _stt_token = token
                _stt_token_scope = scope
                _stt_token_expires_at = expires_at
            return token

        last_error = f"Sber OAuth HTTP {response.status_code}: {response.text[:300]}"

    raise RuntimeError(last_error or "Sber OAuth failed")


def _strip_ssml(text: str) -> str:
    import re

    text = re.sub(r"<[^>]+>", "", text)
    return " ".join(text.split())


def _extract_transcript(payload_text: str) -> str:
    try:
        payload = json.loads(payload_text)
    except json.JSONDecodeError:
        return payload_text.strip()

    found: list[str] = []

    def collect(value: Any, parent_key: str = "") -> None:
        if isinstance(value, str):
            if parent_key in {"result", "text", "transcript", "normalized_text", "normalizedText"}:
                text = value.strip()
                if text and text not in found:
                    found.append(text)
            return
        if isinstance(value, list):
            for item in value:
                if isinstance(item, str):
                    text = item.strip()
                    if text and text not in found:
                        found.append(text)
                else:
                    collect(item, parent_key)
            return
        if isinstance(value, dict):
            for key, child in value.items():
                collect(child, str(key))

    collect(payload)
    return " ".join(found).strip()


def _format_extension(audio_format: str) -> str:
    return ".ogg" if audio_format == "opus" else f".{audio_format.lstrip('.')}"


class SberSaluteTTSBackend:
    """Preset-voice TTS backend backed by Sber SaluteSpeech REST API."""

    model_size = "cloud"

    async def load_model(self, model_size: str = "cloud") -> None:
        return None

    async def load_model_async(self, model_size: str = "cloud") -> None:
        return await self.load_model(model_size)

    def unload_model(self) -> None:
        return None

    def is_loaded(self) -> bool:
        return bool(os.getenv("SBER_SALUTE_AUTH_KEY", "").strip())

    def _get_model_path(self, model_size: str = "cloud") -> str:
        return "sber-salute-cloud"

    def _is_model_cached(self, model_size: str = "cloud") -> bool:
        return True

    async def create_voice_prompt(
        self,
        audio_path: str,
        reference_text: str,
        use_cache: bool = True,
    ) -> tuple[dict, bool]:
        return {
            "voice_type": "preset",
            "preset_engine": "sber_salute",
            "preset_voice_id": os.getenv("SBER_SALUTE_TTS_VOICE", DEFAULT_TTS_VOICE),
        }, False

    async def combine_voice_prompts(
        self,
        audio_paths: list[str],
        reference_texts: list[str],
    ) -> tuple[np.ndarray, str]:
        return await _combine_voice_prompts(
            audio_paths, reference_texts, sample_rate=SBER_SAMPLE_RATE
        )

    async def generate(
        self,
        text: str,
        voice_prompt: dict,
        language: str = "ru",
        seed: Optional[int] = None,
        instruct: Optional[str] = None,
    ) -> tuple[np.ndarray, int]:
        return await asyncio.to_thread(self._generate_sync, text, voice_prompt)

    def _generate_sync(self, text: str, voice_prompt: dict) -> tuple[np.ndarray, int]:
        voice = (
            str(voice_prompt.get("preset_voice_id") or "").strip()
            or os.getenv("SBER_SALUTE_TTS_VOICE", "").strip()
            or DEFAULT_TTS_VOICE
        )
        audio_format = (
            os.getenv("SBER_SALUTE_TTS_FORMAT", "").strip()
            or os.getenv("SBER_SALUTE_FORMAT", "").strip()
            or DEFAULT_TTS_FORMAT
        ).lower()
        content_type = os.getenv("SBER_SALUTE_TTS_CONTENT_TYPE", "").strip()
        if content_type.lower() in {"", "auto", "application/auto"}:
            content_type = "application/ssml" if text.lstrip().startswith("<speak") else "application/text"

        params = {"format": audio_format, "voice": voice}

        def post(body: str, body_content_type: str) -> httpx.Response:
            with httpx.Client(timeout=_timeout(), verify=_verify_tls()) as client:
                return client.post(
                    _synth_url(),
                    params=params,
                    content=body.encode("utf-8"),
                    headers={
                        "Authorization": f"Bearer {_access_token(purpose='tts')}",
                        "Content-Type": body_content_type,
                        "Accept": "audio/ogg;codecs=opus" if audio_format == "opus" else "audio/*",
                        "User-Agent": _user_agent(),
                    },
                )

        response = post(text, content_type)
        if response.status_code == 400 and content_type == "application/ssml":
            logger.warning("Sber rejected SSML body, retrying as plain text")
            text = _strip_ssml(text)
            response = post(text, "application/text")

        if response.status_code >= 400:
            raise RuntimeError(f"Sber SaluteSpeech TTS HTTP {response.status_code}: {response.text[:300]}")

        suffix = _format_extension(audio_format)
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(response.content)
            tmp_path = tmp.name
        try:
            audio, sr = load_audio(tmp_path, sample_rate=SBER_SAMPLE_RATE, mono=True)
            logger.info("Generated speech with Sber SaluteSpeech voice=%s format=%s", voice, audio_format)
            return audio.astype(np.float32), sr
        finally:
            Path(tmp_path).unlink(missing_ok=True)


class SberSaluteSTTBackend:
    """Short-form STT backend backed by Sber SaluteSpeech REST API."""

    model_size = "sber_salute"

    async def load_model(self, model_size: str = "sber_salute") -> None:
        return None

    async def load_model_async(self, model_size: str = "sber_salute") -> None:
        return None

    def unload_model(self) -> None:
        return None

    def is_loaded(self) -> bool:
        return bool(os.getenv("SBER_SALUTE_AUTH_KEY", "").strip())

    async def transcribe(
        self,
        audio_path: str,
        language: Optional[str] = None,
        model_size: Optional[str] = None,
    ) -> str:
        return await asyncio.to_thread(
            self._transcribe_sync,
            audio_path,
            model_size or os.getenv("SBER_SALUTE_RECOGNITION_MODEL", DEFAULT_STT_MODEL),
        )

    def _transcribe_sync(self, audio_path: str, model_name: str) -> str:
        if not os.getenv("SBER_SALUTE_AUTH_KEY", "").strip():
            raise ValueError("SBER_SALUTE_AUTH_KEY is not set")

        suffix = Path(audio_path).suffix.lower()
        if suffix in {".ogg", ".oga"}:
            prepared = audio_path
            content_type = "audio/ogg;codecs=opus"
            cleanup_path = None
        elif suffix == ".wav":
            prepared = audio_path
            content_type = "audio/x-wav"
            cleanup_path = None
        else:
            audio, sr = load_audio(audio_path, sample_rate=SBER_SAMPLE_RATE, mono=True)
            cleanup = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
            cleanup.close()
            import soundfile as sf

            sf.write(cleanup.name, audio, sr, format="WAV")
            prepared = cleanup.name
            content_type = "audio/x-wav"
            cleanup_path = Path(cleanup.name)

        content_type = (
            os.getenv("SBER_SALUTE_STT_CONTENT_TYPE", "").strip()
            or os.getenv("SBER_SALUTE_TELEGRAM_CONTENT_TYPE", "").strip()
            or content_type
        )

        params: dict[str, str] = {}
        if model_name:
            params["model"] = model_name

        try:
            with open(prepared, "rb") as audio_file:
                with httpx.Client(timeout=_timeout(), verify=_verify_tls()) as client:
                    response = client.post(
                        _recognize_url(),
                        params=params,
                        content=audio_file.read(),
                        headers={
                            "Authorization": f"Bearer {_access_token(purpose='stt')}",
                            "Content-Type": content_type,
                            "Accept": "application/json",
                            "User-Agent": _user_agent(),
                        },
                    )
        finally:
            if cleanup_path:
                cleanup_path.unlink(missing_ok=True)

        if response.status_code >= 400:
            raise RuntimeError(f"Sber SaluteSpeech STT HTTP {response.status_code}: {response.text[:300]}")

        transcript = _extract_transcript(response.text)
        if not transcript:
            raise RuntimeError("Sber SaluteSpeech returned empty transcript")
        logger.info("Transcribed audio via Sber SaluteSpeech model=%s", model_name)
        return transcript
