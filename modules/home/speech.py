"""Short Korean voice questions. Audio stays in memory and is never saved to DB."""
import base64
import binascii
import io
import os
import threading
from pathlib import Path

from shared.home_activity.common import Problem, require

MAX_BYTES = 4 * 1024 * 1024
MAX_SECONDS = 30
_inference = threading.Lock()
_model = None


def load_model():
    global _model
    if _model is None:
        try:
            from faster_whisper import WhisperModel
            cache = Path(os.environ.get('AIMEAL_DATA_DIR', Path(__file__).resolve().parents[2] / 'var' / 'home_activity')) / 'models'
            _model = WhisperModel(os.environ.get('AIMEAL_WHISPER_MODEL', 'small'),
                device=os.environ.get('AIMEAL_WHISPER_DEVICE', 'cpu'),
                compute_type=os.environ.get('AIMEAL_WHISPER_COMPUTE_TYPE', 'int8'),
                download_root=str(cache), cpu_threads=4, num_workers=1)
        except Exception as exc:
            raise Problem(503, '지금은 음성을 글자로 바꿀 수 없어요. 잠시 후 다시 시도하거나 질문을 직접 입력해 주세요.', 'SPEECH_UNAVAILABLE') from exc
    return _model


def decode_question(raw):
    """Decode incrementally, enforcing duration before inference or large allocation."""
    try:
        import av
        import numpy as np
    except ImportError as exc:
        raise Problem(503, '음성 인식 패키지가 설치되지 않았어요. 서버 실행 환경을 확인해 주세요.', 'SPEECH_UNAVAILABLE') from exc
    chunks, samples = [], 0
    try:
        with av.open(io.BytesIO(raw)) as container:
            require(bool(container.streams.audio), '오디오가 없는 파일입니다.', 422)
            resampler = av.AudioResampler(format='s16', layout='mono', rate=16000)
            for frame in container.decode(audio=0):
                for converted in resampler.resample(frame):
                    samples += converted.samples
                    require(samples <= (MAX_SECONDS + .5) * 16000, '음성 질문은 30초 이내로 녹음해 주세요.', 413)
                    chunks.append(converted.to_ndarray().reshape(-1))
            for converted in resampler.resample(None):
                samples += converted.samples
                require(samples <= (MAX_SECONDS + .5) * 16000, '음성 질문은 30초 이내로 녹음해 주세요.', 413)
                chunks.append(converted.to_ndarray().reshape(-1))
    except Problem:
        raise
    except Exception as exc:
        raise Problem(422, '녹음 파일을 읽을 수 없어요. 다시 녹음해 주세요.', 'INVALID_AUDIO') from exc
    require(samples >= 1600, '녹음이 너무 짧아요. 질문을 말한 뒤 종료해 주세요.', 422)
    return np.concatenate(chunks).astype('float32') / 32768.0


def transcribe_question(body):
    mime = body.get('mime', '')
    require(isinstance(mime, str) and mime.split(';')[0] in
            {'audio/webm', 'audio/ogg', 'audio/mp4', 'audio/wav', 'audio/x-wav'}, '지원하지 않는 녹음 형식입니다.', 415)
    data = body.get('data')
    require(isinstance(data, str) and 0 < len(data) <= 4 * ((MAX_BYTES + 2) // 3), '녹음 파일은 4MB 이하여야 합니다.', 413)
    try:
        raw = base64.b64decode(data, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise Problem(400, '녹음 데이터를 확인해 주세요.') from exc
    require(0 < len(raw) <= MAX_BYTES, '녹음 파일은 4MB 이하여야 합니다.', 413)
    require(_inference.acquire(blocking=False), '다른 음성을 인식하고 있어요. 잠시 후 다시 시도해 주세요.', 429, 'SPEECH_BUSY')
    try:
        audio = decode_question(raw)
        model = load_model()
        try:
            segments, _ = model.transcribe(audio, language='ko', task='transcribe',
                vad_filter=True, condition_on_previous_text=False, beam_size=5)
            text = ' '.join(segment.text.strip() for segment in segments).strip()
        except Exception as exc:
            raise Problem(503, '음성을 인식하지 못했어요. 잠시 후 다시 녹음해 주세요.', 'SPEECH_FAILED') from exc
        require(bool(text), '말소리를 찾지 못했어요. 마이크에 가까이 대고 다시 녹음해 주세요.', 422, 'NO_SPEECH')
        require(len(text) <= 500, '질문이 너무 길어요. 짧게 나누어 다시 녹음해 주세요.', 422)
        return {'text': text, 'language': 'ko', 'engine': 'faster-whisper'}
    finally:
        _inference.release()


if __name__ == '__main__':
    load_model()
    print('Whisper model ready.')
