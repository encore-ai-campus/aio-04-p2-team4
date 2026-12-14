"""faster-whisper 로컬 한국어 인식. 외부 음성 API 호출 없음."""
from functools import lru_cache
from io import BytesIO
from threading import Lock
from .config import ROOT, RecipeError, setting

MAX_BYTES = 10 * 1024 * 1024
MAX_SECONDS = 60
MIMES = {"audio/webm", "audio/ogg", "audio/wav", "audio/x-wav", "audio/mpeg", "audio/mp4"}
_lock = Lock()


@lru_cache(maxsize=1)
def model():
    try:
        from faster_whisper import WhisperModel
        return WhisperModel(setting("RECIPES_WHISPER_MODEL", "base"), device="cpu", compute_type="int8",
                            download_root=str(ROOT / ".cache" / "whisper"))
    except (ImportError, OSError, RuntimeError, ValueError):
        raise RecipeError("음성 모델을 준비하지 못했어요. 패키지 설치와 최초 모델 다운로드를 확인해 주세요.") from None


def transcribe(audio: bytes, content_type: str, preview: bool = False) -> dict:
    if content_type.split(";", 1)[0] not in MIMES:
        raise RecipeError("WEBM·OGG·WAV·MP3·MP4 음성을 사용해 주세요.", 422)
    if not audio or len(audio) > MAX_BYTES:
        raise RecipeError("음성은 10MB 이하로 올려 주세요.", 422)
    if not _lock.acquire(blocking=False):
        raise RecipeError("다른 음성을 처리 중이에요. 잠시 후 다시 시도해 주세요.", 429)
    try:
        segments, info = model().transcribe(BytesIO(audio), language="ko", beam_size=1 if preview else 5, vad_filter=True,
                                            condition_on_previous_text=False,
                                            hotwords="토마토 달걀 계란 두부 냉장고 레시피")
        if info.duration > MAX_SECONDS:
            raise RecipeError("음성은 60초 이하로 녹음해 주세요.", 422)
        text = " ".join(segment.text.strip() for segment in segments).strip()
        if not text and not preview:
            raise RecipeError("말소리를 찾지 못했어요. 다시 녹음해 주세요.", 422)
        return {"text": text, "engine": "faster-whisper", "language": "ko", "partial": preview}
    except RecipeError:
        raise
    except Exception:
        raise RecipeError("음성을 읽지 못했어요. 다시 녹음해 주세요.", 422) from None
    finally:
        _lock.release()
