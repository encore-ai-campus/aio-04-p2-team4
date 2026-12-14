"""Reusable local Korean speech-to-text for shopping and future main chat."""
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock


class SpeechUnavailable(Exception):
    pass


# 자주 쓰는 말을 알려 주면 '코팡'·'걸리'처럼 잘못 듣는 일이 줄어듦 (없는 말을 넣지는 않음)
HOTWORDS = "마켓컬리 컬리 쿠팡 B마트 하나로마트 장바구니 이번 달 지난달 식비 예산 두부 우유 달걀 대파"

_model = None
_model_lock = Lock()


def _get_model():
    global _model
    if _model is not None:
        return _model
    with _model_lock:
        if _model is None:
            try:
                from faster_whisper import WhisperModel
            except ImportError as error:
                raise SpeechUnavailable("음성 인식 패키지가 설치되지 않았어요.") from error
            try:
                _model = WhisperModel("base", device="cpu", compute_type="int8")
            except Exception as error:
                raise SpeechUnavailable("음성 모델을 준비하지 못했어요. 네트워크와 모델 설치 상태를 확인해 주세요.") from error
    return _model


def transcribe_audio(audio: bytes, suffix: str = ".webm") -> str:
    model = _get_model()
    path = None
    try:
        with NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(audio)
            path = Path(tmp.name)
        segments, _ = model.transcribe(str(path), language="ko", beam_size=3, vad_filter=True, hotwords=HOTWORDS)
        return " ".join(segment.text.strip() for segment in segments).strip()
    finally:
        if path:
            path.unlink(missing_ok=True)
