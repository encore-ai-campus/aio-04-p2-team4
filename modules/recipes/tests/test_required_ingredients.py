"""Generic fridge requests keep their ID-based search without OpenAI."""
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest
from modules.recipes.config import RecipeError
from modules.recipes.integration import home_recipe_provider, recipe_answer
from modules.recipes.schemas import RecommendationRequest
from modules.recipes.service import recommend
from modules.recipes.matching import EMPTY_MESSAGE, FALLBACK_NOTICE


def snapshot(rows=None, unknown=None):
    return dict(embedding_text="달걀, 모르는재료", input_names=["달걀","모르는재료"],
        unrecognized_inputs=unknown if unknown is not None else ["모르는재료"],
        source_stale=True, ingredients_version=19, embedded_ingredients_version=5,
        recipes=rows or [], primary_match_count=len(rows or []),
        fallback_used=len(rows or [])<=3, minimum_coverage_percent=40 if len(rows or [])<=3 else 75)


@pytest.mark.parametrize('entry', ['home','recipe','fridge','legacy_text'])
def test_every_entry_uses_authenticated_standard_search_without_ai(entry):
    repo=Mock()
    repo.recommend_by_ingredients.return_value=snapshot()
    fid=str(uuid4())
    with ExitStack() as stack:
        for target in ('modules.recipes.intent.interpret','modules.recipes.embeddings.embed',
                       'modules.recipes.ingredient_comparison.post_json',
                       'modules.recipes.fridge_embeddings.current_fridge_vector',
                       'modules.recipes.repository.RecipeRepository.search',
                       'modules.recipes.repository.RecipeRepository.search_model'):
            stack.enter_context(patch(target,side_effect=AssertionError('Forbidden recommendation dependency')))
        stack.enter_context(patch('modules.recipes.integration.RecipeRepository',return_value=repo))
        if entry=='home':
            result=home_recipe_provider(SimpleNamespace(connection=Mock()),fid,'user','레시피 추천해줘',include_metadata=True)
            assert recipe_answer(result)['unrecognized_inputs']==['모르는재료']
        else:
            result=recommend(RecommendationRequest(fridge_id=fid,text='냉장고 재료로 레시피 추천해줘',
                mode='text' if entry=='legacy_text' else 'fridge' if entry=='fridge' else 'auto'),'user',repo)
        assert result['recipes']==[]
        assert result['unrecognized_inputs']==['모르는재료']
        assert result['source_stale'] is False
        assert result['warnings']==[]
        assert result['search_text']=='달걀, 모르는재료'
    repo.recommend_by_ingredients.assert_called_once_with(fid,'user',20)
    repo.save_fridge_vector.assert_not_called()
    repo.fridge_refresh_snapshot.assert_not_called()


def test_all_twenty_home_cards_and_missing_names_are_preserved():
    rows=[dict(id=str(uuid4()),title=f'요리 {i}',owned_count=4,total_count=5,coverage_percent=80,
               missing_ingredients=['마늘'],ingredients_raw='') for i in range(20)]
    for row in rows:
        row['recipe_id']=row['id']
    repo=Mock()
    repo.recommend_by_ingredients.return_value=snapshot(rows)
    with patch('modules.recipes.integration.RecipeRepository',return_value=repo):
        result=home_recipe_provider(SimpleNamespace(connection=Mock()),str(uuid4()),'user','레시피 추천해줘',include_metadata=True)
    answer=recipe_answer(result)
    assert len(answer['recipeCards'])==20
    assert answer['recipeCards'][0]['owned_count']==4
    assert answer['recipeCards'][0]['missing_ingredients']==['마늘']
    assert answer['engine']=='recipe-ingredients'


def test_empty_success_uses_exact_message_without_fallback_notice():
    repo=Mock()
    repo.recommend_by_ingredients.return_value=snapshot()
    result=recommend(RecommendationRequest(fridge_id=uuid4()),'user',repo)
    assert result['message']==EMPTY_MESSAGE=='보유하고 계신 재료로 만들 수 있는 레시피가 없어요. 냉장고를 채워보세요😊🍆🥕🥔🫑🫛'
    assert result['fallback_notice']==''
    assert result['recipes']==[]
    assert recipe_answer(result)['text']==EMPTY_MESSAGE


def test_nonempty_fallback_is_announced_in_api_and_home_chat():
    rid=str(uuid4())
    row=dict(id=rid,recipe_id=rid,title='요리',owned_count=2,total_count=5,coverage_percent=40,
             missing_ingredients=['마늘','양파','두부'],unrecognized_inputs=[])
    repo=Mock()
    repo.recommend_by_ingredients.return_value=snapshot([row])
    result=recommend(RecommendationRequest(fridge_id=uuid4()),'user',repo)
    assert result['fallback_notice']==result['message']==FALLBACK_NOTICE
    result['recipeCards']=[dict(row,name='요리')]
    assert recipe_answer(result)['text'] == '만들어보세요!🍆🥕🥔🫛🫑(보유율 40%이상인 레시피들로 추천해요😊)'
    assert EMPTY_MESSAGE not in recipe_answer(result)['text']


@pytest.mark.parametrize('filters',[{'require_all_ingredients':True},{'minimum_similarity':0.5}])
def test_old_filters_do_not_silently_change_the_coverage_rule(filters):
    repo=Mock()
    with pytest.raises(RecipeError) as error:
        recommend(RecommendationRequest(fridge_id=uuid4(),**filters),'user',repo)
    assert error.value.status==422
    repo.recommend_by_ingredients.assert_not_called()


def test_recipe_stream_skips_ai_and_inventory_planning():
    from modules.home.streaming import _run
    job=Mock()
    job.cancelled.is_set.return_value=False
    fallback=dict(engine='recipe-ingredients',text='추천',recipeCards=[])
    with patch('modules.home.streaming.stream_reply',side_effect=AssertionError('No OpenAI')), \
         patch('modules.home.streaming.plan_inventory_chat',side_effect=AssertionError('No inventory planner')):
        _run(job,'레시피 추천해줘',[],None,fallback)
    job.emit.assert_called_once_with('추천')
    job.finish.assert_called_once_with(fallback)
