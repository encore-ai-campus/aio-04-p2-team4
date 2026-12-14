import {API, api, element, addImage, number} from './common.js';
import {LiveVoiceInput} from './live-voice.js';
const $ = id => document.getElementById(id);
let busy = false;
let voice = null;
let selectedFridgeId = null;
const entry = new URLSearchParams(location.search);
function feedback(text, loading = false) {
  $('feedback').hidden = !text;
  $('feedback').textContent = text;
  $('feedback').classList.toggle('loading',loading);
}
function setBusy(value) {
  busy = value;
  for (const id of ['submit','fridge-button','mic']) $(id).disabled = value;
  $('submit').textContent = value ? '레시피 찾는 중…' : '✧ 레시피 찾기';
  $('results').setAttribute('aria-busy',String(value));
}
function render(result) {
  $('results').hidden = false;
  $('result-label').textContent = result.ingredient_only_used ? '요청한 재료를 포함한 대체 추천' : result.requested_ingredients?.length ? '요청한 재료를 포함해 찾은' : '내 냉장고의 재료로 찾은';
  $('result-count').textContent = `${result.count}개의 레시피`;
  $('search-summary').textContent = result.requested_inputs?.length
    ? `요청한 재료 · ${result.requested_inputs.join(', ')} / 현재 보유 재료 · ${result.search_text || '없음'}`
    : `현재 보유 재료 · ${result.search_text || '없음'}`;
  $('result-notice').textContent = [result.notice,...(result.warnings || [])].join(' ');
  $('unrecognized-inputs').hidden = !result.unrecognized_inputs?.length;
  $('unrecognized-inputs').textContent = result.unrecognized_inputs?.length ? `인식하지 못한 재료: ${result.unrecognized_inputs.join(', ')}` : '';
  $('recipe-grid').replaceChildren();
  for (const recipe of result.recipes) {
    const card = element('a','recipe-card');
    const cardFridgeId=result.fridge_id || selectedFridgeId;
    // 상세 화면의 '장보기에 담기'가 부족한 재료를 알 수 있게 저장 (보유율을 계산한 경우만)
    card.addEventListener('click',()=>{
      const key='aimeal-recipe-missing:'+cardFridgeId+':'+recipe.recipe_id;
      try {
        if (recipe.coverage_percent != null && Array.isArray(recipe.missing_ingredients)) sessionStorage.setItem(key,JSON.stringify(recipe.missing_ingredients));
        else sessionStorage.removeItem(key);
      } catch {}
    });
    card.href = `${API}/page/detail/${encodeURIComponent(recipe.recipe_id)}` + (selectedFridgeId ? '?fridge_id='+encodeURIComponent(selectedFridgeId) : '');
    const picture = element('div','card-image');
    addImage(picture,recipe.cover_small_source_url,recipe.title);
    picture.append(element('span','similarity',recipe.coverage_percent == null ? '지정 재료 포함 · 보유율 미적용' : `${result.requested_ingredients?.length ? '지정 재료 포함 기준 보유율' : '재료 종류 보유율'} ${Number(recipe.coverage_percent).toFixed(2)}%`));
    const body = element('div','card-body');
    const tags = element('div','tags');
    for (const label of [recipe.dish_type,recipe.cooking_method].filter(Boolean)) tags.append(element('span','tag',label));
    body.append(tags,element('h3','',recipe.title),element('p','',recipe.ingredients_raw || '상세 화면에서 재료를 확인해 주세요.'));
    if (recipe.coverage_percent != null) {
      body.append(element('p','',`재료 종류 ${recipe.total_count}종 중 ${recipe.owned_count}종 ${result.requested_ingredients?.length ? '충족 (지정 재료 포함)' : '보유'}`));
      body.append(element('p','missing-ingredients',`부족한 재료: ${recipe.missing_ingredients?.length ? recipe.missing_ingredients.join(', ') : '없음 (재료 종류 기준)'}`));
    } else body.append(element('p','','보유율 조건을 적용하지 않았어요. 상세 화면에서 필요한 재료를 확인해 주세요.'));
    const foot = element('div','card-foot');
    foot.append(element('span','',recipe.energy_kcal == null ? '식약처 레시피' : `${number(recipe.energy_kcal)} kcal`),element('span','card-link','레시피 보기'));
    body.append(foot);card.append(picture,body);$('recipe-grid').append(card);
  }
}
async function search(mode = 'auto', fridgeId = null) {
  if (busy) return;
  if (voice && voice.state !== 'idle') {voiceStatus('녹음을 마친 뒤 레시피를 찾아주세요.');return;}
  const text = $('request').value.trim();
  if (!(fridgeId || selectedFridgeId)) {await chooseFridge();return;}
  setBusy(true);feedback('냉장고의 재료 종류 보유율을 계산하고 있어요…',true);
  $('feedback').scrollIntoView({block:'nearest',behavior:'smooth'});
  $('results').hidden = true;
  try {
    const result = await api('/recommend',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({mode:'fridge',text,fridge_id:fridgeId || selectedFridgeId,limit:20})});
    if (result.mode === 'fridge' && result.fridge_id) {
      selectedFridgeId=result.fridge_id;
      try {sessionStorage.setItem('aimeal-fridge',selectedFridgeId);} catch {}
    }
    render(result);
    // Only a successful response can show the no-recipes or expanded-search notice.
    feedback(result.recipes.length ? (result.fallback_notice || '') : result.message);
    if (!result.recipes.length || result.fallback_notice) {
      $('feedback').scrollIntoView({block:'nearest',behavior:'smooth'});
      return;
    }
    // 결과가 화면 아래에 있어 버튼이 반응하지 않은 것처럼 보이지 않도록 이동합니다.
    $('results').scrollIntoView({block:'start',behavior:window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth'});
    $('results-title').tabIndex=-1;
    $('results-title').focus({preventScroll:true});
  } catch (error) {
    feedback(error.message);
    $('feedback').scrollIntoView({block:'nearest',behavior:'smooth'});
    if (error.status === 409 && /냉장고를 선택/.test(error.message)) await chooseFridge(false);
  } finally {setBusy(false);}
}
$('search-form').addEventListener('submit',event => {event.preventDefault();search();});
$('request').addEventListener('keydown',event => {if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {event.preventDefault();search();}});
for (const button of document.querySelectorAll('[data-query]')) button.addEventListener('click',() => {$('request').value=button.dataset.query;$('request').focus();});

async function chooseFridge(autoSelect = true) {
  try {
    const fridges = await api('/fridges');
    if (!fridges.length) {feedback('연결된 냉장고가 없어요. 냉장고를 먼저 등록해 주세요.');return;}
    const preferred = fridges.find(fridge=>fridge.id === selectedFridgeId);
    if (preferred && autoSelect) {await search('fridge',preferred.id);return;}
    if (fridges.length === 1 && autoSelect) {await search('fridge',fridges[0].id);return;}
    $('fridge-list').replaceChildren();
    for (const fridge of fridges) {
      const button = element('button','fridge-choice');button.type='button';
      const copy=element('div');copy.append(element('strong','',fridge.name),element('small','',fridge.ingredient_names?.join(', ') || '현재 보유 재료가 없어요.'));
      button.append(copy,element('span','','추천받기'));
      button.addEventListener('click',() => {$('fridge-dialog').close();selectedFridgeId=fridge.id;$('fridge-context').textContent='추천에 사용할 냉장고 · '+fridge.name;$('results').hidden=true;search('fridge',fridge.id);});
      $('fridge-list').append(button);
    }
    $('fridge-dialog').showModal();
  } catch (error) {feedback(error.message);}
}
$('fridge-button').addEventListener('click',() => chooseFridge());
$('close-dialog').addEventListener('click',() => $('fridge-dialog').close());

// 브라우저는 PCM을 수집하고, 서버의 로컬 faster-whisper가 중간/최종 인식을 합니다.
function voiceStatus(text) {$('voice-status').hidden=!text;$('voice-status').textContent=text;}
voice=new LiveVoiceInput({
  input:$('request'),
  onStart:()=>feedback(''),
  onStatus:voiceStatus,
  onError:message=>{feedback(message);voiceStatus('');},
  onPhase:phase=>{
    const active=phase!=='idle';
    $('request').readOnly=active;
    $('submit').disabled=active || busy;
    $('fridge-button').disabled=active || busy;
    $('mic').disabled=busy || phase==='starting' || phase==='finalizing';
    $('mic').setAttribute('aria-pressed',String(phase==='recording'));
    $('mic-label').textContent=phase==='recording' ? '녹음 마치기' : phase==='starting' ? '마이크 준비 중…' : phase==='finalizing' ? '마지막 인식 중…' : '음성으로 말하기';
  }
});
$('mic').addEventListener('click',()=>voice.toggle());
window.addEventListener('pagehide',()=>voice.cancel());
// Old public/vector results must not be restored as current private coverage results.
try {sessionStorage.removeItem('aimeal_recipe_result');} catch {}

async function initializeFridgeContext() {
  $('recipe-login').href='/api/profile/screen?view=login&next='+encodeURIComponent(location.pathname+location.search);
  try {
    const fridges=await api('/fridges');
    let remembered=null;
    try {remembered=sessionStorage.getItem('aimeal-fridge');} catch {}
    const requested=entry.get('fridge_id');
    const selected=fridges.find(f=>f.id === requested) || (!requested && (fridges.find(f=>f.selected) || fridges.find(f=>f.id === remembered) || (fridges.length === 1 ? fridges[0] : null)));
    if (requested && !selected) {feedback('선택한 냉장고에 참여 권한이 없어요. 홈에서 냉장고를 다시 선택해 주세요.');return;}
    selectedFridgeId=selected?.id || null;
    $('fridge-context').textContent=selected ? '사용 중인 냉장고 · '+selected.name+' · 현재 보유 재료 종류만 비교하며 수량은 비교하지 않아요.' : '여러 냉장고가 있다면 추천 버튼에서 선택해 주세요.';
    if (entry.get('mode') === 'fridge') {
      if (selectedFridgeId) await search('fridge',selectedFridgeId);
      else await chooseFridge(false);
    }
  } catch(error) {
    if(error.status === 401) {$('login-prompt').hidden=false;$('fridge-context').textContent='로그인하면 홈에서 등록한 냉장고 재료를 그대로 사용할 수 있어요.';}
    else $('fridge-context').textContent=error.message;
  }
}
initializeFridgeContext();
