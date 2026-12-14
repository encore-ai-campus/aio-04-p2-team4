"""외부 API 없이 권한·캐시 사용 경로·잘못된 입력·렌더링 자원 검증."""
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.recipes.config import RecipeError
from modules.recipes.embeddings import DIMENSIONS, FRIDGE_VERSION, validate_vector
from modules.recipes.repository import RecipeRepository
from modules.recipes.router import router
from modules.recipes.schemas import InterpretedRequest, RecommendationRequest
from modules.recipes.service import recommend
from modules.recipes.speech import transcribe
from modules.recipes.intent import interpret


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_pages_and_assets(client):
    for path in ["/page", "/page/detail/" + str(uuid4()), "/page/recipes.css", "/page/recommendations.js",
                 "/page/detail.js", "/page/common.js", "/page/aimeal_logo.svg", "/page/PretendardVariable.woff2"]:
        assert client.get("/api/recipes" + path).status_code == 200


def test_openai_provider_and_structured_output(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-key")
    monkeypatch.setenv("OPENAI_LLM_MODEL", "gpt-4.1-mini")
    monkeypatch.setenv("GEMINI_API_KEY", "must-not-be-used")
    response = {"choices": [{"message": {"content": '{"search_text":"토마토, 계란","ingredients":["토마토","계란"],"required_ingredients":["토마토","계란"],"needs_clarification":false,"excluded_ingredients":[],"use_fridge":false}'}}]}
    with patch("modules.recipes.intent.post_json", return_value=response) as post:
        parsed = interpret("토마토와 계란 레시피 추천")
    url, key, payload, label = post.call_args.args
    assert url == "https://api.openai.com/v1/chat/completions"
    assert key == "test-openai-key"
    assert payload["model"] == "gpt-4.1-mini"
    assert payload["response_format"]["json_schema"]["strict"] is True
    assert parsed.ingredients == ["토마토", "계란"]


def test_recommendation_card_target_loads_detail_page_and_data(client):
    rid = str(uuid4())
    recipe = {"id": rid, "title": "토마토소스 달걀볶음", "steps": [
        {"source_step_no": 1, "instruction": "재료를 손질합니다.", "source_image_url": None}]}
    with patch("modules.recipes.router.RecipeRepository") as repository:
        repository.return_value.detail.return_value = recipe
        response = client.get("/api/recipes/" + rid)
    assert response.status_code == 200
    assert response.json()["title"] == "토마토소스 달걀볶음"
    page = client.get("/api/recipes/page/detail/" + rid)
    assert page.status_code == 200
    assert '/api/recipes/page/detail.js' in page.text
    assert 'id="steps"' in page.text


def test_changed_javascript_is_revalidated(client):
    response = client.get("/api/recipes/page/recommendations.js")
    assert response.headers["cache-control"] == "no-cache"


def test_private_fridge_requires_login(client):
    assert client.get("/api/recipes/fridges").status_code == 401
    assert client.post("/api/recipes/recommend", json={"mode": "fridge"}).status_code == 401


def test_cross_origin_and_invalid_ids(client):
    assert client.post("/api/recipes/recommend", headers={"Origin": "https://other.example"}, json={"text": "두부"}).status_code == 403
    assert client.get("/api/recipes/not-a-uuid").status_code == 422
    assert client.get("/api/recipes/page/.env").status_code == 404


@pytest.mark.parametrize("payload", [{"text": "a" * 1501}, {"text": "두부", "limit": 99},
                                      {"mode": "invalid"}, {"user_id": str(uuid4())}])
def test_invalid_inputs(client, payload):
    assert client.post("/api/recipes/recommend", json=payload).status_code == 422


@pytest.mark.parametrize("vector", [[1.0] * 383, [float("nan")] * DIMENSIONS, [0.0] * DIMENSIONS])
def test_invalid_vectors(vector):
    with pytest.raises(RecipeError):
        validate_vector(vector)


def test_legacy_text_mode_still_requires_authentication():
    with pytest.raises(RecipeError) as error:
        recommend(RecommendationRequest(mode="text", text="토마토"))
    assert error.value.status == 401


@pytest.mark.parametrize('name',['간장','저염간장','저염 간장'])
def test_required_and_excluded_soy_sauce_search_uses_same_aliases(name):
    cursor=Mock()
    cursor.fetchall.return_value=[]
    manager=Mock()
    manager.__enter__=Mock(return_value=cursor)
    manager.__exit__=Mock(return_value=False)
    repo=RecipeRepository()
    with patch.object(repo,'cursor',return_value=manager):
        repo.search((1,)*DIMENSIONS,'text-embedding-3-small',required=[name],excluded=[name])
    import json
    params=cursor.execute.call_args.args[1]
    assert json.loads(params[3])==[['간장','저염간장','저염 간장']]
    assert params[4]==['간장','저염간장','저염 간장']


def test_selected_fridge_calls_only_standard_matching():
    repo=Mock()
    repo.recommend_by_ingredients.return_value={
        "embedding_text":None,"input_names":[],"unrecognized_inputs":[],
        "recipes":[],"source_stale":True,"ingredients_version":2,"embedded_ingredients_version":1,
        "primary_match_count":0,"fallback_used":True,"minimum_coverage_percent":40}
    fid=uuid4()
    result=recommend(RecommendationRequest(fridge_id=fid),"verified-user",repo)
    repo.recommend_by_ingredients.assert_called_once_with(str(fid),"verified-user",20)
    repo.search.assert_not_called()
    repo.search_model.assert_not_called()
    repo.fridge_vector.assert_not_called()
    repo.save_fridge_vector.assert_not_called()
    assert result["recipes"]==[]
    assert result["source_stale"] is False


def test_fridge_does_not_silently_pick_another_membership():
    repo = Mock()
    repo.fridges.return_value = [{"id": uuid4()}, {"id": uuid4()}]
    with pytest.raises(RecipeError) as error:
        recommend(RecommendationRequest(mode="fridge"), "verified-user", repo)
    assert error.value.status == 409


def test_stale_fridge_vector_is_rejected():
    cursor = Mock()
    cursor.fetchone.return_value = {"embedding_status": "ready", "embedding": "[]", "ingredients_version": 3,
        "embedded_ingredients_version": 2, "embedding_model": "text-embedding-3-small",
        "embedding_version": FRIDGE_VERSION, "embedding_text": "두부"}
    repo = RecipeRepository()
    manager = Mock()
    manager.__enter__ = Mock(return_value=cursor)
    manager.__exit__ = Mock(return_value=False)
    with patch.object(repo, "cursor", return_value=manager), pytest.raises(RecipeError) as error:
        repo.fridge_vector(str(uuid4()), "verified-user", "text-embedding-3-small")
    assert error.value.status == 409


def test_audio_uses_faster_whisper_and_duration_limit():
    fake_model = Mock()
    fake_model.transcribe.return_value = ([SimpleNamespace(text=" 토마토와 계란 ")], SimpleNamespace(duration=2))
    with patch("modules.recipes.speech.model", return_value=fake_model):
        assert transcribe(b"test audio", "audio/wav")["text"] == "토마토와 계란"
        fake_model.transcribe.return_value = ([], SimpleNamespace(duration=61))
        with pytest.raises(RecipeError) as error:
            transcribe(b"test audio", "audio/wav")
    assert error.value.status == 422


def test_invalid_audio(client):
    assert client.post("/api/recipes/transcribe", files={"file": ("test.txt", b"hello", "text/plain")}).status_code == 422
