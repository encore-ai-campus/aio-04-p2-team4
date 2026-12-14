"""Shared speech API; the main AI chat can call this endpoint too."""
from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel

from .service import SpeechUnavailable, transcribe_audio


router = APIRouter(prefix="/api/speech", tags=["speech"])
MAX_AUDIO_BYTES = 10 * 1024 * 1024
SUFFIXES = {
    "audio/webm": ".webm", "audio/wav": ".wav", "audio/x-wav": ".wav",
    "audio/mpeg": ".mp3", "audio/mp4": ".mp4", "audio/ogg": ".ogg",
}


class Transcript(BaseModel):
    text: str
    engine: str = "faster-whisper"
    language: str = "ko"


@router.post("/transcribe", response_model=Transcript, summary="음성을 한국어 텍스트로 변환")
def transcribe(file: UploadFile = File(...)) -> Transcript:
    content_type = (file.content_type or "").split(";", 1)[0]
    if content_type not in SUFFIXES:
        raise HTTPException(422, "WEBM·WAV·MP3·MP4·OGG 음성만 올릴 수 있어요.")
    audio = file.file.read(MAX_AUDIO_BYTES + 1)
    if not audio or len(audio) > MAX_AUDIO_BYTES:
        raise HTTPException(422, "음성은 10MB 이하로 녹음해 주세요.")
    try:
        text = transcribe_audio(audio, SUFFIXES[content_type])
    except SpeechUnavailable as error:
        raise HTTPException(503, str(error)) from error
    except Exception as error:
        raise HTTPException(422, "음성을 읽지 못했어요. 다시 녹음해 주세요.") from error
    if not text:
        raise HTTPException(422, "말소리를 찾지 못했어요. 다시 녹음해 주세요.")
    return Transcript(text=text)
