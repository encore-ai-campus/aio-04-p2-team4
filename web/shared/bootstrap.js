"use strict";

async function sessionBootstrap() {
  const session = await api('/api/session');
  csrfToken = session.csrf || '';
  authenticatedUser = session.user;
  renderAccountLabel();
  if (!session.user) {
    resetConversation();
    activeFridge = null;
    state = {profile:'',inventory:[],shopping:[],timeline:[],consumptions:[],members:[],budget:0};
    workspacePicker.hide();
    refreshHome();
    renderRoute(false);
    return;
  }
  // 로그인 확인 후 보호된 API를 병렬로 요청한다.
  const [fridges, received] = await Promise.all([
    api('/api/fridges'),
    api('/api/invitations')]);
  fridgeList = fridges.items;
  invitations = received.items;
  let preferred = entityId(sessionStorage.getItem('aimeal-fridge'));
  if (new URLSearchParams(location.search).get('chat_embed')==='1') {
    // The menu's current server selection wins over an older home sessionStorage value.
    activeFridge=null;
    const response=await fetch('/api/recipes/fridges',{credentials:'same-origin',cache:'no-store',headers:featureAuthHeaders()});
    const current=await response.json().catch(()=>null);
    if (!response.ok) throw apiResponseError(response.status,current||{},'/api/recipes/fridges');
    if (!Array.isArray(current)) throw new Error('선택한 냉장고를 확인하지 못했어요. 다시 열어 주세요.');
    preferred=entityId(current.find(item=>item.selected)?.id || current[0]?.id);
  }
  activeFridge = fridgeList.some(item => item.id === preferred) ? preferred : fridgeList[0]?.id;
  if (activeFridge) {
    await api('/api/active-fridge','POST',{fridge_id:activeFridge});
    sessionStorage.setItem('aimeal-fridge',activeFridge);
  }
  // 냉장고 상태와 대화 기록은 서로 필요 없으니 동시에 불러온다
  await Promise.all([
    (activeFridge ? loadState() : Promise.resolve()).then(() => renderRoute(false)),
    loadConversation()]);
}

// Refresh account/membership on return without replacing an in-progress form.
async function refreshSessionContext() {
  const session = await api('/api/session');
  if (!session.user || session.user.id !== authenticatedUser?.id) {
    resetConversation();
    await sessionBootstrap();
    notify('계정이 변경되어 현재 로그인 상태를 반영했어요.');
    return;
  }
  const [fridges, received] = await Promise.all([api('/api/fridges'),api('/api/invitations')]);
  csrfToken = session.csrf;
  authenticatedUser = session.user;
  renderAccountLabel();
  if (!fridges.items.some(fridge => fridge.id === activeFridge)) {
    sessionStorage.removeItem('aimeal-fridge');
    await sessionBootstrap();
    navigate('home');
    notify('냉장고 참여 상태가 변경되어 사용 가능한 냉장고로 이동했어요.');
    return;
  }
  fridgeList = fridges.items;
  invitations = received.items;
  renderWorkspace();
}

let lastRefresh = Date.now();
window.addEventListener('focus',() => {
  if (!authenticatedUser || chatPending || document.querySelector('dialog[open]') || Date.now()-lastRefresh<15000) return;
  lastRefresh = Date.now();
  refreshSessionContext().catch(error => notify(error.message));
});

sessionBootstrap().catch(error => {
  notify(error.message);
  showPanel('연결 확인','<p class="detail">' + escapeText(error.message) + '</p><button type="button" class="primary service-retry" id="retry-bootstrap">다시 연결</button>');
  home.hidden = true; featurePage.hidden = false;
  $('#retry-bootstrap').addEventListener('click',() => location.reload());
}).finally(() => {
  window.dispatchEvent(new Event('aimeal-chat-ready'));
  document.body.classList.remove('booting');
  document.body.removeAttribute('aria-busy');
  playBrandIntro();
});
