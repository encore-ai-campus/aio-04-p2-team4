"""로그인·선택 냉장고·자동 벡터 갱신·홈 카드 연결의 회귀 테스트."""
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from modules.recipes.config import RecipeError
from modules.recipes.fridge_embeddings import current_fridge_vector
from modules.recipes.integration import home_recipe_provider, is_recipe_question, recipe_answer
from modules.home.router import router as home_router
from shared.home_activity.dependencies import CurrentUser, get_current_user
from shared.home_activity.dependencies import get_db
from shared.fridge_context import ACTIVE_FRIDGE_COOKIE
from fastapi import Request, Response


def stale():
    return RecipeError("stale",409)


def test_pending_fridge_is_embedded_and_saved_with_observed_version():
    repo=Mock()
    repo.fridge_vector.side_effect=stale()
    repo.fridge_refresh_snapshot.return_value={"names":["토마토","달걀","토마토"],"ingredients_version":7}
    repo.save_fridge_vector.return_value=True
    with patch("modules.recipes.fridge_embeddings.embed",return_value=(1,)*384) as embed:
        value=current_fridge_vector(repo,"fridge","user","text-embedding-3-small")
    embed.assert_called_once_with("달걀, 토마토","text-embedding-3-small")
    assert value["embedding_text"]=="달걀, 토마토"
    assert repo.save_fridge_vector.call_args.args[2]==7


def test_unchanged_fridge_does_not_embed_again():
    repo=Mock()
    repo.fridge_vector.return_value={"vector":(1,)*384,"embedding_text":"토마토"}
    with patch("modules.recipes.fridge_embeddings.embed") as embed:
        current_fridge_vector(repo,"fridge","user","text-embedding-3-small")
    embed.assert_not_called()
    repo.save_fridge_vector.assert_not_called()


def test_changed_during_embedding_is_not_saved_as_current():
    repo=Mock()
    repo.fridge_vector.side_effect=stale()
    repo.fridge_refresh_snapshot.return_value={"names":["토마토"],"ingredients_version":1}
    repo.save_fridge_vector.return_value=False
    with patch("modules.recipes.fridge_embeddings.embed",return_value=(1,)*384),pytest.raises(RecipeError) as error:
        current_fridge_vector(repo,"fridge","user","text-embedding-3-small")
    assert error.value.status==409
    assert repo.save_fridge_vector.call_count==2


def test_no_ingredients_does_not_spend_embedding_tokens():
    repo=Mock()
    repo.fridge_vector.side_effect=stale()
    repo.fridge_refresh_snapshot.return_value={"names":[],"ingredients_version":0}
    with patch("modules.recipes.fridge_embeddings.embed") as embed,pytest.raises(RecipeError) as error:
        current_fridge_vector(repo,"fridge","user","text-embedding-3-small")
    assert error.value.status==422
    embed.assert_not_called()


def test_no_membership_does_not_refresh_vectors():
    repo=Mock()
    repo.fridge_vector.side_effect=RecipeError("forbidden",404)
    with patch("modules.recipes.fridge_embeddings.embed") as embed,pytest.raises(RecipeError):
        current_fridge_vector(repo,"fridge","user","text-embedding-3-small")
    embed.assert_not_called()


def test_home_state_uses_standard_matching_without_refresh():
    fid=str(uuid4())
    with patch("modules.recipes.integration.RecipeRepository") as cls:
        repo=cls.return_value
        repo.recommend_by_ingredients.return_value={
            "embedding_text":"달걀","input_names":["달걀"],"unrecognized_inputs":[],
            "recipes":[],"source_stale":True,"ingredients_version":2,"embedded_ingredients_version":1,
            "primary_match_count":0,"fallback_used":True,"minimum_coverage_percent":40}
        assert home_recipe_provider(SimpleNamespace(connection=Mock()),fid,"user")==[]
        repo.recommend_by_ingredients.assert_called_once_with(fid,"user",20)
        repo.save_fridge_vector.assert_not_called()
        repo.search.assert_not_called()


@pytest.mark.parametrize("text,expected",[("내 냉장고 재료로 레시피 추천해줘",True),("토마토로 뭐 만들어 먹을까",True),
    ("토마토 샀어 등록해줘",False),("이번 달 가계부 보여줘",False),("레시피 말고 재료 삭제해",False)])
def test_recipe_intent_does_not_replace_other_features(text,expected):
    assert is_recipe_question(text)==expected


def test_home_recipe_cards_preserve_ids_without_inventing_cooking_time():
    rid=str(uuid4())
    answer=recipe_answer([{"id":rid,"name":"토마토 달걀볶음","time":None}])
    assert answer["matches"]==[rid]
    assert answer["recipeCards"][0]["name"]=="토마토 달걀볶음"
    assert answer["engine"]=="recipe-ingredients"
    assert '토마토 달걀볶음' not in answer['text']


def test_chat_fallback_uses_requested_copy_without_duplicate_recipe_list():
    answer = recipe_answer({'recipeCards': [{'id':'recipe', 'name':'사과 새우 북엇국', 'cover_small_source_url':'https://example.com/recipe.jpg'}],
                            'fallback_used':True, 'minimum_coverage_percent':40})
    assert answer['text'] == '만들어보세요!🍆🥕🥔🫛🫑(보유율 40%이상인 레시피들로 추천해요😊)'
    assert answer['recipeCards'][0]['cover_small_source_url'] == 'https://example.com/recipe.jpg'


@pytest.mark.parametrize('requested', [False, True])
def test_chat_primary_uses_requested_seventy_five_percent_copy(requested):
    answer = recipe_answer({'recipeCards':[{'id':'recipe', 'name':'요리'}],
                            'minimum_coverage_percent':75, 'fallback_used':False,
                            'requested_ingredients':['새우'] if requested else []})
    assert answer['text'] == '만들어보세요!🍆🥕🥔🫛🫑(보유율 75%이상인 레시피들로 추천해요😊)'


def test_chat_keeps_ingredient_only_and_empty_result_explanations():
    message = '보유 재료 기준에 맞는 요리가 없어, 요청하신 재료가 들어간 레시피를 추천해드려요.'
    answer = recipe_answer({'recipeCards':[{'id':'recipe', 'name':'요리'}], 'ingredient_only_used':True,
                            'fallback_used':True, 'minimum_coverage_percent':40, 'message':message})
    assert answer['text'] == message
    assert recipe_answer({'recipeCards':[], 'message':'재료명을 확인해 주세요.'})['text'] == '재료명을 확인해 주세요.'


def test_active_fridge_cookie_is_only_set_after_membership_check():
    app=FastAPI();app.include_router(home_router)
    uid,fid=str(uuid4()),str(uuid4())
    app.dependency_overrides[get_current_user]=lambda:CurrentUser(uid)
    with TestClient(app) as client,patch("modules.home.router.authorized_fridge",return_value=fid) as authorize:
        response=client.post("/api/home/active-fridge",json={"fridge_id":fid})
        assert response.status_code==200
        assert client.cookies[ACTIVE_FRIDGE_COOKIE]==fid
        assert "HttpOnly" in response.headers["set-cookie"]
        authorize.assert_called_once_with(uid,fid)
        authorize.side_effect=HTTPException(404,"forbidden")
        denied=client.post("/api/home/active-fridge",json={"fridge_id":str(uuid4())})
        assert denied.status_code==404
        assert client.cookies[ACTIVE_FRIDGE_COOKIE]==fid


def test_all_feature_routers_and_home_provider_are_registered():
    from app import app
    assert callable(app.state.home_recipe_provider)
    with TestClient(app) as client:
        for feature in ["recipes","activity","auth","budget","home","profile","receipt","shopping","fridge"]:
            assert client.get(f"/api/{feature}/status").status_code==200
        assert client.get("/aimeal/").status_code==200


def test_shared_scope_uses_home_selection_instead_of_default_fridge():
    import asyncio
    from shared.login_scope import login_scope
    from shared.database import current_fridge
    uid,fid=str(uuid4()),str(uuid4())
    request=Request({"type":"http","method":"GET","path":"/api/shopping/items",
        "headers":[(b"cookie",f"{ACTIVE_FRIDGE_COOKIE}={fid}".encode())]})
    async def run():
        async for _ in login_scope(request,Response()):
            assert str(current_fridge())==fid
        assert current_fridge() is None
    with patch("shared.login_scope.enabled",return_value=True),patch("shared.login_scope.logged_in_user",return_value=SimpleNamespace(id=uid)),patch("shared.login_scope.authorized_fridge",return_value=fid) as authorize,patch("shared.login_scope.ensure_fridge") as default:
        asyncio.run(run())
    authorize.assert_called_once_with(uid,fid)
    default.assert_not_called()


def test_recipe_auth_reuses_refresh_cookie_and_response():
    from modules.recipes.auth import optional_user
    from shared.supabase_account import REFRESH_COOKIE
    uid=str(uuid4())
    request=Request({"type":"http","method":"GET","path":"/api/recipes/fridges",
        "headers":[(b"cookie",f"{REFRESH_COOKIE}=example".encode())]})
    response=Response()
    with patch("modules.recipes.auth.configuration",return_value=Mock()) as config,patch("modules.recipes.auth.authenticated_user",return_value=SimpleNamespace(id=uid)) as refresh:
        assert optional_user(request,response)==uid
    refresh.assert_called_once_with(request,response,config.return_value)


def test_home_creates_first_fridge_when_membership_list_is_empty():
    app=FastAPI();app.include_router(home_router)
    uid,fid=str(uuid4()),str(uuid4())
    db=Mock();db.execute.side_effect=[[],[{"id":fid,"name":"새 냉장고","role":"owner"}]]
    app.dependency_overrides[get_current_user]=lambda:CurrentUser(uid)
    app.dependency_overrides[get_db]=lambda:db
    with TestClient(app) as client,patch("modules.home.router.ensure_fridge",return_value=fid) as create:
        response=client.get('/api/home/fridges')
    assert response.status_code==200
    assert response.json()['items'][0]['id']==fid
    create.assert_called_once_with(uid)


def test_recipe_choice_updates_common_fridge_after_authorized_recommendation():
    from modules.recipes.router import router
    app=FastAPI();app.include_router(router)
    fid=str(uuid4())
    result={"mode":"fridge","fridge_id":fid,"recipes":[],"count":0}
    with TestClient(app) as client,patch('modules.recipes.router.optional_user',return_value='verified-user'),patch('modules.recipes.router.recommend',return_value=result):
        response=client.post('/api/recipes/recommend',json={"mode":"fridge","fridge_id":fid})
        assert response.status_code==200
        assert client.cookies[ACTIVE_FRIDGE_COOKIE]==fid
