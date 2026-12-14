from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.recipes.router import router
from modules.recipes.speech import transcribe


def test_preview_can_return_empty_text_before_speech_is_detected():
    engine=Mock()
    engine.transcribe.return_value=([],SimpleNamespace(duration=1.5))
    with patch('modules.recipes.speech.model',return_value=engine):
        result=transcribe(b'partial wav','audio/wav',preview=True)
    assert result['text']==''
    assert result['partial'] is True
    assert engine.transcribe.call_args.kwargs['beam_size']==1


def test_preview_parameter_reaches_faster_whisper_endpoint():
    app=FastAPI();app.include_router(router)
    with TestClient(app) as client,patch('modules.recipes.router.transcribe',return_value={'text':'토마토와','partial':True}) as call:
        response=client.post('/api/recipes/transcribe?preview=true',files={'file':('voice.wav',b'pcm','audio/wav')})
    assert response.status_code==200
    call.assert_called_once_with(b'pcm','audio/wav',True)


def test_worklet_and_live_recognition_scripts_are_served():
    app=FastAPI();app.include_router(router)
    with TestClient(app) as client:
        for name in ['audio-capture.js','live-voice.js','pcm-worklet.js']:
            response=client.get('/api/recipes/page/'+name)
            assert response.status_code==200
            assert 'javascript' in response.headers['content-type']
