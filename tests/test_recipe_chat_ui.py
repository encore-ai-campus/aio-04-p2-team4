"""Browser checks for recipe chat bubbles; opt in with AIMEAL_BROWSER_TESTS=1."""
import os
from pathlib import Path
from urllib.parse import urlparse

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(os.getenv('AIMEAL_BROWSER_TESTS') != '1', reason='Opt-in browser checks')
COPY = '만들어보세요!🍆🥕🥔🫛🫑(보유율 40%이상인 레시피들로 추천해요😊)'


@pytest.fixture
def page():
    playwright = pytest.importorskip('playwright.sync_api')
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(channel='msedge', headless=True)
        page = browser.new_page(viewport={'width':1100, 'height':850})
        def route(request):
            path = urlparse(request.request.url).path
            if path == '/':
                request.fulfill(body='''<!doctype html><html lang="ko"><meta charset="utf-8">
                    <link rel="stylesheet" href="/styles.css"><link rel="stylesheet" href="/pages.css">
                    <link rel="stylesheet" href="/features/main/chat.css">
                    <section class="chat-page" style="display:block;height:auto;padding:24px;margin:0 auto;max-width:1100px">
                    <div id="conversation"></div></section></html>''',content_type='text/html')
            elif path == '/sample.jpg' and (ROOT/'.cache/chat-recipe-sample.jpg').exists():
                request.fulfill(path=str(ROOT/'.cache/chat-recipe-sample.jpg'),content_type='image/jpeg')
            else:
                target=(ROOT/'web'/path.lstrip('/')).resolve()
                if target.is_relative_to(ROOT/'web') and target.is_file():
                    request.fulfill(path=str(target))
                else:
                    request.fulfill(status=404,body='')
        page.route('**/*',route)
        page.goto('http://aimeal.test/')
        page.add_script_tag(content='''
            const $ = selector => document.querySelector(selector);
            const recipes = [];
            const activeFridge = 'test-fridge';
            const messageTime = new Intl.DateTimeFormat('ko-KR',{hour:'2-digit',minute:'2-digit'});
            const escapeText = text => {const node=document.createElement('span');node.textContent=text ?? '';return node.innerHTML;};
            function updateChatView() {}
        ''')
        source=(ROOT/'web/features/main/chat.js').read_text(encoding='utf-8')
        page.add_script_tag(content=source[source.index('function recipeChatText('):source.index('async function loadConversation(')])
        yield page
        browser.close()


def test_internal_counter_hidden_only_in_assistant_display(page):
    question='양배추의 수량과 단위를 알려 주세요. 예: 양배추 2개'
    stored=question+'\n정보 확인 1/3'
    page.evaluate("text => appendChat('assistant',{text})",stored)
    assert page.locator('.chat-assistant .chat-bubble > p').inner_text()==question
    page.evaluate("text => appendChat('user',text)",stored)
    assert page.locator('.chat-user .chat-bubble > p').inner_text()==stored
    page.evaluate("() => appendChat('assistant',{text:'양배추 1/3개를 확인해 주세요.'})")
    assert page.locator('.chat-assistant .chat-bubble > p').last.inner_text()=='양배추 1/3개를 확인해 주세요.'
    diagnostic='AI 인증을 확인하지 못해 기본 답변을 표시합니다. 서버의 API 키와 권한을 확인해 주세요.'
    page.evaluate("notice => appendChat('assistant',{text:'현재 이용 가능한 기능이에요.',notice})",diagnostic)
    note=page.locator('.chat-assistant .service-note').last.inner_text()
    assert note=='지금은 답변을 생성할 수 없어요. 잠시 후 다시 시도해 주세요.'
    page.evaluate("() => appendChat('assistant',{text:'허용되지 않은 도구 선택입니다.'})")
    assert page.locator('.chat-assistant .chat-bubble > p').last.inner_text()=='요청을 처리하지 못했어요. 잠시 후 다시 시도해 주세요.'
    for message in ['삭제할 재료를 선택해 주세요.', '답변을 저장하지 못했어요.', '답변 생성을 중지했어요.', '재고가 변경되었어요. 다시 요청해 주세요.']:
        assert page.evaluate('text => assistantDisplayText(text)',message)==message
    page.evaluate("text => appendChat('user',text)",diagnostic)
    assert page.locator('.chat-user .chat-bubble > p').last.inner_text()==diagnostic


def test_saved_completed_inventory_answer_has_no_footer(page):
    for name in ['chat-inventory-edits.js', 'chat-inventory.js']:
        page.add_script_tag(content=(ROOT/'web/features/main'/name).read_text(encoding='utf-8'))
    for kind in [None, 'dialogue', 'update', 'delete']:
        action={'id':'completed-action', 'status':'completed'}
        if kind:
            action['kind']=kind
        page.evaluate("content => appendChat('assistant',content)", {
            'text':'내 냉장고에 저장했어요.\n된장 1개 · 소비기한 2027-01-03',
            'inventoryAction':action, 'panel':'fridge', 'label':'내 냉장고 확인'})
    assert page.locator('.chat-bubble .service-note').count()==0
    assert page.get_by_role('button',name='내 냉장고 확인').count()==4
    assert '된장 1개' in page.locator('#conversation').inner_text()


def answer():
    return {'engine':'recipe-ingredients','text':'추천 후보가 적어 재료 보유율 40% 이상인 요리까지 함께 보여드려요\n· 사과 새우 북엇국\n요리 카드에서 필요한 재료와 조리 순서를 확인해 주세요.',
            'fallback_used':True,'minimum_coverage_percent':40,'requested_ingredients':['새우'],
            'matches':['recipe-1','recipe-2'], 'notice':'기본 양념 제외 기준의 재료 종류 보유율입니다.',
            'recipeCards':[{'id':'recipe-1','name':'사과 새우 북엇국','cover_small_source_url':'/sample.jpg',
                            'coverage_percent':60,'owned_count':3,'total_count':5,'missing_ingredients':['북어채','사과']},
                           {'id':'recipe-2','name':'새우완자찜','cover_small_source_url':'/missing.jpg',
                            'coverage_percent':50,'owned_count':4,'total_count':8,'missing_ingredients':['마늘']}]}


def test_bubbles_show_single_list_thumbnails_and_preserve_other_notices(page):
    errors=[]
    page.on('pageerror', lambda error:errors.append(str(error)))
    page.evaluate("content => appendChat('assistant',content)",answer())
    assert page.locator('.chat-bubble > p').first.inner_text() == COPY
    assert page.get_by_role('button',name='사과 새우 북엇국 · 레시피 보기').count() == 1
    assert page.locator('[data-recipe="recipe-1"]').get_attribute('data-recipe') == 'recipe-1'
    assert '기본 양념 제외 기준' not in page.locator('#conversation').inner_text()
    assert '부족한 재료: 북어채, 사과' in page.locator('#conversation').inner_text()
    page.locator('[data-recipe="recipe-1"]').click()
    assert page.evaluate("JSON.parse(sessionStorage.getItem('aimeal-recipe-missing:test-fridge:recipe-1'))")==['북어채','사과']
    page.wait_for_function("document.querySelector('[data-recipe=recipe-2] img').hidden")
    assert page.get_by_role('button',name='새우완자찜 · 레시피 보기').is_visible()
    for width in (1100,390):
        page.set_viewport_size({'width':width,'height':850})
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        if (ROOT/'.cache/chat-recipe-sample.jpg').exists():
            page.wait_for_function("document.querySelector('[data-recipe=recipe-1] img').naturalWidth > 0")
            page.screenshot(path=str(ROOT/f'.cache/chat-recipe-{width}.png'), full_page=True)
    page.evaluate("() => appendChat('assistant',{text:'연결을 확인해 주세요.\\n다시 시도해 주세요.',notice:'서버에 연결하지 못했어요.'})")
    assert '서버에 연결하지 못했어요.' in page.locator('#conversation').inner_text()
    page.evaluate("text => appendChat('user',text)",'요리 추천해줘')
    assert page.locator('.chat-user .chat-bubble').inner_text() == '요리 추천해줘'
    assert not errors


def test_primary_ingredient_only_and_unsafe_image_cases(page):
    value=answer()
    value.update(fallback_used=False,minimum_coverage_percent=75,text='75% 이상인 레시피예요.\n· 중복 목록')
    value['recipeCards'][0]['cover_small_source_url']='javascript:alert(1)'
    page.evaluate("content => appendChat('assistant',content)",value)
    assert page.locator('.chat-bubble > p').first.inner_text() == '만들어보세요!🍆🥕🥔🫛🫑(보유율 75%이상인 레시피들로 추천해요😊)'
    assert page.locator('[data-recipe="recipe-1"] img').count() == 0
    assert COPY not in page.locator('#conversation').inner_text()
    value.update(ingredient_only_used=True,text='요청하신 재료가 들어간 레시피를 추천해드려요.',fallback_used=True,minimum_coverage_percent=None)
    page.evaluate("content => appendChat('assistant',content)",value)
    assert page.locator('.chat-bubble').last.locator('p').first.inner_text() == value['text']
