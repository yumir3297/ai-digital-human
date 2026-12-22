import base64
import logging
from typing import Any

import httpx

from app.core.logging import private_provider_http_logs
from app.services.provider_budget import ProviderBudgetExceeded, get_active_provider_budget
from app.services.qa.stream_events import SSECleanupContext
from app.services.tts.base import BaseTTSService, TTSAudio


logger = logging.getLogger(__name__)

NATIVE_TTS_URL = "https://dashscope.aliyuncs.com/api/v1/services/audio/tts/SpeechSynthesizer"
COMPATIBLE_TTS_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1/audio/speech"

_MPEG1_LAYER3_KBPS = (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320)
_MPEG2_LAYER3_KBPS = (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160)


def _has_mp3_frames(content: bytes) -> bool:
    """Require two consecutive complete Layer III frames without decoding audio."""
    offset = 0
    if content.startswith(b"ID3"):
        # ID3v2 is metadata: skip its syncsafe length and optional v2.4 footer.
        if len(content) < 10 or any(byte >= 128 for byte in content[6:10]):
            return False
        tag_size = 0
        for byte in content[6:10]:
            tag_size = (tag_size << 7) | byte
        offset = 10 + tag_size
        if content[3] == 4 and content[5] & 0x10:
            offset += 10

    stream_format = None
    for _ in range(2):
        if len(content) < offset + 4:
            return False
        sync, flags, rate, _ = content[offset:offset + 4]
        if sync != 0xFF or (flags & 0xE6) != 0xE2:  # Frame sync and Layer III.
            return False
        version = (flags >> 3) & 0b11
        bitrate_index = rate >> 4
        sample_rate_index = (rate >> 2) & 0b11
        if version == 1 or bitrate_index in (0, 15) or sample_rate_index == 3:
            return False
        if stream_format is not None and stream_format != (version, sample_rate_index):
            return False
        stream_format = version, sample_rate_index

        sample_rate = (44100, 48000, 32000)[sample_rate_index]
        if version == 3:  # MPEG-1
            frame_length = 144_000 * _MPEG1_LAYER3_KBPS[bitrate_index] // sample_rate
        else:  # MPEG-2 or MPEG-2.5
            sample_rate //= 2 if version == 2 else 4
            frame_length = 72_000 * _MPEG2_LAYER3_KBPS[bitrate_index] // sample_rate
        offset += frame_length + ((rate >> 1) & 1)
    return len(content) >= offset


def _encode_mp3(content: bytes) -> str:
    if not _has_mp3_frames(content):
        return ""
    return base64.b64encode(content).decode("ascii")


class BailianTTSService(BaseTTSService):
    def __init__(
        self,
        api_key: str,
        base_url: str = NATIVE_TTS_URL,
        model: str = "cosyvoice-v3-flash",
        voice: str = "longwan_v3",
        timeout_seconds: float = 30.0,
        use_compatible_api: bool = False,
    ):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.voice = voice
        self.timeout_seconds = timeout_seconds
        self.use_compatible_api = use_compatible_api

    async def synthesize(self, text: str) -> TTSAudio:
        if not text.strip():
            return TTSAudio(base64_audio="", duration_ms=0, provider="bailian")

        budget = get_active_provider_budget()
        if budget is not None and budget.enabled:
            raise ProviderBudgetExceeded("Bailian TTS is unsupported under provider budget")

        with private_provider_http_logs():
            if self.use_compatible_api:
                return await self._synthesize_compatible(text)
            return await self._synthesize_native(text)

    async def _synthesize_compatible(self, text: str) -> TTSAudio:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        payload = {
            "model": self.model,
            "input": text,
            "voice": self.voice,
            "response_format": "mp3",
        }

        try:
            async with SSECleanupContext(httpx.AsyncClient(timeout=self.timeout_seconds)) as client:
                response = await client.post(self.base_url, json=payload, headers=headers)
                response.raise_for_status()
                audio_data = _encode_mp3(response.content)
                if not audio_data:
                    logger.warning("Bailian TTS (compatible) returned no audio.")
                    return TTSAudio(base64_audio="", duration_ms=0, provider="bailian_unavailable")

                logger.info("Bailian TTS (compatible) success.")
                return TTSAudio(
                    base64_audio=audio_data,
                    duration_ms=self._estimate_duration(text),
                    provider="bailian",
                )
        except httpx.HTTPStatusError as exc:
            logger.error(
                "Bailian TTS (compatible) failed: status=%s",
                exc.response.status_code,
            )
            return TTSAudio(
                base64_audio="",
                duration_ms=0,
                provider="bailian_unavailable",
            )
        except Exception:
            logger.error("Bailian TTS (compatible) synthesis failed.")
            return TTSAudio(
                base64_audio="",
                duration_ms=0,
                provider="bailian_unavailable",
            )

    async def _synthesize_native(self, text: str) -> TTSAudio:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        payload = {
            "model": self.model,
            "input": {
                "text": text,
            },
            "parameters": {
                "voice": self.voice,
                "format": "mp3",
                "sample_rate": 24000,
            },
        }

        try:
            async with SSECleanupContext(httpx.AsyncClient(timeout=self.timeout_seconds)) as client:
                response = await client.post(self.base_url, json=payload, headers=headers)
                response.raise_for_status()
                audio_data = _encode_mp3(response.content)
                result = {}
                content_type = response.headers.get("content-type", "").strip().lower()
                if not audio_data and response.content and not content_type.startswith("audio/"):
                    result = response.json()
                    audio_data = await self._resolve_audio_data(result, client)

                if not audio_data:
                    logger.warning("Bailian TTS (native) returned no audio.")
                    return TTSAudio(base64_audio="", duration_ms=0, provider="bailian_unavailable")

                duration_ms = self._extract_duration_ms(result) or self._estimate_duration(text)
                return TTSAudio(
                    base64_audio=audio_data,
                    duration_ms=duration_ms,
                    provider="bailian",
                )

        except httpx.HTTPStatusError as exc:
            logger.error(
                "Bailian TTS (native) failed: status=%s",
                exc.response.status_code,
            )
            return TTSAudio(
                base64_audio="",
                duration_ms=0,
                provider="bailian_unavailable",
            )
        except Exception:
            logger.error("Bailian TTS (native) synthesis failed.")
            return TTSAudio(
                base64_audio="",
                duration_ms=0,
                provider="bailian_unavailable",
            )

    async def _resolve_audio_data(
        self,
        result: dict[str, Any],
        client: httpx.AsyncClient,
    ) -> str:
        output = result.get("output") or {}
        audio_value = output.get("audio") or output.get("audio_url")

        if isinstance(audio_value, dict):
            audio_value = (
                audio_value.get("data")
                or audio_value.get("base64")
                or audio_value.get("url")
            )

        if not isinstance(audio_value, str) or not audio_value.strip():
            return ""

        audio_value = audio_value.strip()
        if audio_value.startswith(("http://", "https://")):
            audio_response = await client.get(audio_value)
            audio_response.raise_for_status()
            return _encode_mp3(audio_response.content)

        if audio_value.startswith("data:") and "," in audio_value:
            audio_value = audio_value.split(",", 1)[1]

        # The browser accepts wrapped or unpadded standard Base64.
        encoded = "".join(audio_value.split())
        if not encoded.endswith("="):
            encoded += "=" * (-len(encoded) % 4)
        try:
            content = base64.b64decode(encoded, validate=True)
        except ValueError:
            return ""
        return encoded if _has_mp3_frames(content) else ""

    @staticmethod
    def _extract_duration_ms(result: dict[str, Any]) -> int:
        output = result.get("output") or {}
        for key in ("duration_ms", "audio_duration_ms"):
            value = output.get(key)
            if isinstance(value, (int, float)) and value > 0:
                return int(value)

        duration = output.get("duration")
        if isinstance(duration, (int, float)) and duration > 0:
            return int(duration * 1000)
        return 0

    def _estimate_duration(self, text: str) -> int:
        char_count = len(text)
        return int(char_count * 200)
