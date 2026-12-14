"use strict";

let submitQuery;
let chatPending = false;
let conversationVersion = 0;
let activeConversationId = null;
let conversations = [];
let conversationLoading = false;
let conversationListError = '';
let conversationListRequest = 0;
let conversationScope = null;
let pendingChatRefreshTimer;
const chatHistoryToggle = $('#chat-history-toggle');
const chatHistoryPanel = $('#chat-history-panel');
const compactChatHistory = matchMedia('(max-width: 900px)');
const chatKeyboard = navigator.virtualKeyboard;

function enterChatFromHome() {
  if (home.hidden || location.hash === '#chat') return;
  navigate('chat');
  // Keep the same input and draft when moving the composer to the chat page.
  question.focus({preventScroll:true});
  if (authenticatedUser && activeFridge && !conversationLoading) refreshConversationList();
}

question.addEventListener('focus', enterChatFromHome);
question.addEventListener('click', enterChatFromHome);

function conversationStorageKey() {
  return 'aimeal-chat:' + authenticatedUser?.id + ':' + activeFridge;
}

function saveConversationSelection() {
  if (authenticatedUser && activeFridge) sessionStorage.setItem(conversationStorageKey(), activeConversationId ?? 'new');
}

function setChatHistoryOpen(open) {
  const atBottom = isChatAtLatest();
  chatHistoryPanel.hidden = !open;
  chatHistoryToggle.setAttribute('aria-expanded', String(open));
  if (atBottom) scrollChatToLatest();
}

function renderConversationList() {
  const disabled = chatPending || conversationLoading;
  $('#new-chat').disabled = disabled;
  $('#conversation-list-status').textContent = assistantDisplayText(conversationListError);
  $('#conversation-list').innerHTML = conversations.map(item => {
    const at = new Date(item.updated_at);
    const stamp = new Intl.DateTimeFormat('ko-KR', {month:'short',day:'numeric',timeZone:'Asia/Seoul'}).format(at);
    return '<div class="conversation-row"><button type="button" class="conversation-item" data-conversation="' + item.id + '" aria-current="' + (item.id === activeConversationId) + '"' + (disabled ? ' disabled' : '') + ' title="' + escapeText(item.title) + '"><strong>' + escapeText(item.title) + '</strong><time datetime="' + escapeText(item.updated_at) + '">' + stamp + '</time></button><button type="button" class="conversation-delete" data-delete-conversation="'+item.id+'" aria-label="'+escapeText(item.title)+' 대화 삭제" title="대화 삭제"'+(disabled?' disabled':'')+'><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7"/></svg></button></div>';
  }).join('') || '<p class="detail">아직 대화가 없어요.<br>첫 질문을 남겨 보세요.</p>';
}

async function refreshConversationList() {
  const request=++conversationListRequest;
  const fridge = activeFridge, userId = authenticatedUser?.id, version = conversationVersion;
  try {
    const result = await api('/api/fridges/' + fridge + '/conversations');
    if (request !== conversationListRequest || fridge !== activeFridge || userId !== authenticatedUser?.id || version !== conversationVersion) return false;
    conversations = result.items;
    conversationListError = '';
    renderConversationList();
    return true;
  } catch (error) {
    if (request === conversationListRequest && version === conversationVersion) {
      conversationListError = '대화 목록을 불러오지 못했어요. 새로고침 후 다시 시도해 주세요.';
      renderConversationList();
    }
    return false;
  }
}

function startNewConversation() {
  if (chatPending || conversationLoading) return;
  chatRetryRequest = null;
  conversationVersion++;
  activeConversationId = null;
  saveConversationSelection();
  $('#conversation').replaceChildren();
  question.value = '';
  setChatPending(false);
  if (compactChatHistory.matches) setChatHistoryOpen(false);
  if (location.hash !== '#chat') navigate('chat');
  question.focus({preventScroll:true});
}

async function selectConversation(id) {
  if (chatPending || conversationLoading) return;
  const fridge = activeFridge, userId = authenticatedUser?.id;
  const version = ++conversationVersion;
  conversationLoading = true;
  updateChatView();
  $('#chat-status').textContent = '이전 대화를 불러오고 있어요…';
  let failure = '';
  try {
    const result = await api('/api/fridges/' + fridge + '/chat?conversationId=' + id);
    if (version !== conversationVersion || fridge !== activeFridge || userId !== authenticatedUser?.id) return;
    activeConversationId = result.conversationId;
    saveConversationSelection();
    question.value = '';
    displayConversationMessages(result.items);
    if (compactChatHistory.matches) setChatHistoryOpen(false);
    scrollChatToLatest();
    $('#chat-title').focus({preventScroll:true});
  } catch (error) {
    if (version === conversationVersion) { failure = error.message; notify(failure); }
  } finally {
    if (version === conversationVersion) {
      conversationLoading = false;
      setChatPending(false);
      if (failure) { $('#chat-status').textContent = assistantDisplayText(failure); $('#chat-status').setAttribute('data-error',''); }
    }
  }
}

function displayConversationMessages(items) {
  clearTimeout(pendingChatRefreshTimer);
  let pending = false;
  $('#conversation').replaceChildren();
  for (const item of items) {
    let content = item.content;
    if (item.role === 'assistant') {
      try { content = JSON.parse(content); } catch { content = {text:content}; }
      if (content.status === 'generating') {
        pending = true;
        content = {...content,notice:'답변 상태를 확인하고 있어요…'};
      }
    }
    const entry=appendChat(item.role,content,item.created_at);
    entry.dataset.messageId=item.id;
  }
  if (typeof restoreChatExpiryQuestion==='function') restoreChatExpiryQuestion(items);
  if (pending) {
    const version = conversationVersion, fridge = activeFridge, user = authenticatedUser?.id;
    pendingChatRefreshTimer = setTimeout(() => {
      if (version === conversationVersion && fridge === activeFridge && user === authenticatedUser?.id && !chatPending && !conversationLoading) {
        loadConversation().catch(() => notify('답변 상태를 불러오지 못했어요. 새로고침해 주세요.'));
      }
    },1500);
  }
}

$('#new-chat').addEventListener('click', startNewConversation);
$('#conversation-list').addEventListener('click', event => {
  const remove=event.target.closest('[data-delete-conversation]');
  if (remove) { confirmConversationDeletion(Number(remove.dataset.deleteConversation),remove); return; }
  const button = event.target.closest('[data-conversation]');
  if (button) selectConversation(Number(button.dataset.conversation));
});

function confirmConversationDeletion(id,trigger) {
  if (chatPending || conversationLoading) return;
  const item=conversations.find(item=>item.id===id); if (!item) return;
  const user=authenticatedUser?.id,fridge=activeFridge;
  const current=()=>authenticatedUser?.id===user && activeFridge===fridge;
  sharingDialog('대화 삭제','<p><strong>'+escapeText(item.title)+'</strong></p><p>이 대화와 질문·답변을 삭제할까요? 냉장고 재고와 활동 기록은 유지돼요.</p>','삭제',dialog=>busy(dialog.querySelector('[data-sharing-confirm]'),async()=>{
    if (!current() || chatPending || conversationLoading) throw new Error('대화 화면이 변경되었어요. 다시 선택해 주세요.');
    conversationLoading=true; updateChatView();
    try {
      await api('/api/fridges/'+fridge+'/conversations/'+id,'DELETE',{createdAt:item.created_at});
      if (!current()) return;
      ++conversationListRequest;
      const wasActive=activeConversationId===id;
      conversations=conversations.filter(item=>item.id!==id);
      conversationLoading=false;
      if (wasActive) startNewConversation();
      else updateChatView();
      if (dialog.isConnected && $('#sharing-dialog')===dialog) {
        closeSharingDialog(false);
        if (wasActive) question.focus({preventScroll:true});
        else (document.querySelector('[data-conversation="'+activeConversationId+'"]') || $('#conversation-list [data-conversation]') || $('#new-chat')).focus({preventScroll:true});
      }
      notify('대화를 삭제했어요.');
    } finally {
      if (current() && conversationLoading) {
        conversationLoading=false; updateChatView();
        if (dialog.isConnected) sharingDialogReturnFocus=document.querySelector('[data-delete-conversation="'+id+'"]') || $('#new-chat');
      }
    }
  }),trigger);
  const dialog = $('#sharing-dialog');
  dialog.classList.add('chat-delete-dialog');
  const cancel = dialog.querySelector('[data-sharing-cancel]');
  cancel.classList.remove('button-text');
  cancel.textContent = '취소';
}
chatHistoryToggle.addEventListener('click', () => setChatHistoryOpen(chatHistoryPanel.hidden));
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && !chatHistoryPanel.hidden && $('#chat-sidebar').contains(document.activeElement)
      && !document.querySelector('dialog[open]')) {
    setChatHistoryOpen(false);
    chatHistoryToggle.focus({preventScroll:true});
  }
});

function mountChatComposer(inChat) {
  const page = $('#chat-page');
  const enteringChat = inChat && page.hidden;
  page.hidden = !inChat;
  document.documentElement.toggleAttribute('data-chat-page', inChat);
  if (inChat) {
    $('#chat-composer-slot').append(form);
    $('#chat-footer').append(floatingMenu);
  } else {
    $('#home-composer-anchor').after(form);
    $('#floating-menu-anchor').after(floatingMenu);
  }
  if (enteringChat) setChatHistoryOpen(!compactChatHistory.matches);
  if (inChat) {
    window.scrollTo(0, 0);
    updateChatViewport();
  }
  setChatActive(Boolean($('#conversation').childElementCount));
}

function updateChatView() {
  const hasMessages = Boolean($('#conversation').childElementCount);
  $('#results').hidden = !hasMessages;
  $('#chat-empty').hidden = hasMessages;
  updateChatSendButton();
  if (typeof updateChatInventoryActions === 'function') updateChatInventoryActions();
  renderConversationList();
  setChatActive(hasMessages);
}

function scrollChatToLatest() {
  if (location.hash !== '#chat') return;
  const scroller = $('#chat-scroll');
  scroller.scrollTop = scroller.scrollHeight;
}

function isChatAtLatest() {
  const scroller = $('#chat-scroll');
  return scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 48;
}

function updateChatViewport() {
  if (location.hash !== '#chat') return;
  const atBottom = isChatAtLatest();
  const viewport = window.visualViewport;
  const top = viewport?.offsetTop ?? 0;
  let height = viewport?.height ?? window.innerHeight;
  if (compactChatHistory.matches && !document.body.classList.contains('chat-embedded')) {
    const keyboard = chatKeyboard?.boundingRect;
    // Use the earliest bottom edge so a keyboard reported by both APIs is counted only once.
    const bottom = Math.min(top + height, window.innerHeight, keyboard?.height ? keyboard.top : Infinity);
    height = Math.max(0, bottom - top);
  }
  const rootStyle = document.documentElement.style;
  rootStyle.setProperty('--chat-viewport-top', Math.round(top) + 'px');
  rootStyle.setProperty('--chat-viewport-height', Math.round(height) + 'px');
  if (atBottom) scrollChatToLatest();
}
window.addEventListener('resize', updateChatViewport);
window.visualViewport?.addEventListener('resize', updateChatViewport);
window.visualViewport?.addEventListener('scroll', updateChatViewport);
chatKeyboard?.addEventListener('geometrychange', updateChatViewport);

function setChatPending(pending) {
  chatPending = pending;
  const button = form.querySelector('.send');
  button.disabled = pending;
  if (pending) button.setAttribute('aria-busy', 'true');
  else button.removeAttribute('aria-busy');
  const status = $('#chat-status');
  status.removeAttribute('data-error');
  if (pending) status.replaceChildren($('#chat-waiting-message').content.cloneNode(true));
  else status.replaceChildren();
  updateChatView();
}

function resetConversation() {
  clearTimeout(pendingChatRefreshTimer);
  abortChatStream();
  stopVoiceCapture();
  conversationVersion++;
  activeConversationId = null;
  conversations = [];
  conversationLoading = false;
  conversationListError = '';
  conversationScope = null;
  $('#conversation').replaceChildren();
  question.value = '';
  setChatPending(false);
}

function recipeChatText(content) {
  if (!['recipe-ingredients', 'recipe-vector'].includes(content.engine) || !content.recipeCards?.length) return content.text;
  if (!content.ingredient_only_used && ((content.fallback_used && content.minimum_coverage_percent === 40) ||
      content.text?.startsWith('추천 후보가 적어 재료 보유율 40% 이상인 요리까지 함께 보여드려요'))) {
    return '만들어보세요!🍆🥕🥔🫛🫑(보유율 40%이상인 레시피들로 추천해요😊)';
  }
  if (!content.ingredient_only_used && (content.minimum_coverage_percent === 75 || content.text?.includes('75% 이상'))) {
    return '만들어보세요!🍆🥕🥔🫛🫑(보유율 75%이상인 레시피들로 추천해요😊)';
  }
  // Stored conversations may still contain the old duplicate bullet list.
  return content.text?.split('\n')[0] || '';
}

function assistantDisplayText(text) {
  // Translate known diagnostics at the display boundary; stored data and logs stay intact.
  const unavailable = '지금은 답변을 생성할 수 없어요. 잠시 후 다시 시도해 주세요.';
  const retry = '요청을 처리하지 못했어요. 잠시 후 다시 시도해 주세요.';
  const replacements = [
    ['AI 인증을 확인하지 못해 기본 답변을 표시합니다. 서버의 API 키와 권한을 확인해 주세요.', unavailable],
    ['AI 요청 한도 또는 이용 가능 잔액을 확인해 주세요. 지금은 기본 답변을 표시합니다.', unavailable],
    ['AI 모델 설정을 확인해 주세요. 지금은 기본 답변을 표시합니다.', unavailable],
    ['AI 인증과 모델 설정을 확인해 주세요.', unavailable],
    ['AI 요청 한도 또는 이용 가능 잔액을 확인해 주세요.', unavailable],
    ['AI 연결 설정이 없어 기본 안내를 표시합니다.', '지금은 대화 기능이 제한되어 이용 가능한 기능을 안내해 드려요.'],
    ['AI 서버에 연결하지 못해 기본 답변을 표시합니다.', '답변을 생성하지 못해 이용 가능한 기능을 안내해 드려요.'],
    ['AI 응답이 지연되거나 내용을 확인하지 못해 기본 답변을 표시합니다.', '답변을 생성하지 못해 이용 가능한 기능을 안내해 드려요.'],
    ['AI 서버 연결을 확인해 주세요.', '연결이 원활하지 않아요. 잠시 후 다시 시도해 주세요.'],
    ['기본 답변을 표시합니다.', '이용 가능한 기능을 안내해 드려요.'],
    ['서버가 재시작되어 답변 생성이 중단됐어요.', '답변이 중단됐어요.'],
    ['서버에 연결할 수 없습니다. 서버 실행 상태를 확인하고 다시 시도해 주세요.', '연결할 수 없어요. 잠시 후 다시 시도해 주세요.'],
    ['조회 DB에 일시적으로 연결하지 못했어요.', '정보를 불러오지 못했어요. 잠시 후 다시 시도해 주세요.'],
    ...['조회 도구 구성이 올바르지 않아요.', '허용되지 않은 도구 선택입니다.',
      '허용되지 않은 조회 도구입니다.', '이 요청에서 허용되지 않은 도구입니다.',
      '조회 도구의 입력 형식을 확인하지 못했어요.', '조회 결과 형식을 검증하지 못했어요.',
      '종료 인자에 데이터를 추가할 수 없어요.', '필요한 조회를 마치기 전에 종료할 수 없어요.',
      '재료명 확인 결과 형식이 올바르지 않아요.'].map(message => [message, retry]),
    ...['조회 판단 횟수를 초과했어요. 요청을 나누어 주세요.', '조회 판단 횟수를 초과했어요.',
      '조회 실행 횟수를 초과했어요.', '같은 조회를 반복할 수 없어요.',
      '같은 조회를 다시 시작할 시간이 부족해요.', '재료명 확인을 시작할 시간이 부족해요. 다시 요청해 주세요.']
      .map(message => [message, '요청을 마치지 못했어요. 다시 요청해 주세요.'])
  ];
  let visible = (text ?? '').split(/\r?\n/).filter(line => !/^\s*정보\s*확인\s*\d+\s*\/\s*\d+\s*$/.test(line)).join('\n');
  for (const [internal, friendly] of replacements) visible = visible.replaceAll(internal, friendly);
  return visible;
}

function appendChat(role, content, at = new Date().toISOString()) {
  const entry = document.createElement('article');
  entry.className = 'chat-exchange';
  const assistant = role === 'assistant';
  const recipeAnswer = assistant && ['recipe-ingredients', 'recipe-vector'].includes(content.engine);
  const text = assistant ? assistantDisplayText(recipeChatText(content)) : content;
  const stamp = '<time class="chat-time" datetime="' + escapeText(at) + '">' + messageTime.format(new Date(at)) + '</time>';
  entry.innerHTML = '<div class="chat-message ' + (assistant ? 'chat-assistant' : 'chat-user') + '"><span class="chat-speaker">' + (assistant ? '에이밀' : '나') + '</span><div class="chat-bubble"><p>' + escapeText(text) + '</p></div>' + stamp + '</div>';
  const bubble = entry.querySelector('.chat-bubble');
  if (assistant) {
    if (typeof renderDomainAction==='function') renderDomainAction(bubble,content);
    if (content.inventoryAction) renderChatInventoryAction(bubble,content.inventoryAction);
    if (content.panel) bubble.insertAdjacentHTML('beforeend','<button type="button" class="result-link" data-panel="' + escapeText(content.panel) + '">' + escapeText(content.label) + '</button>');
    for (const id of content.matches || []) {
      const recipe = (content.recipeCards || []).find(item => item.id === id) || recipes.find(item => item.id === id); if (!recipe) continue;
      const link = document.createElement('button');
      link.type = 'button';
      link.className = 'result-link chat-recipe-link';
      link.dataset.recipe = recipe.id;
      const recipeFridgeId = activeFridge;
      link.addEventListener('click', () => {
        // Keep the clicked card's exact missing list, scoped to this fridge.
        const key = 'aimeal-recipe-missing:' + recipeFridgeId + ':' + recipe.id;
        try {
          if (recipe.coverage_percent != null && Array.isArray(recipe.missing_ingredients)) {
            sessionStorage.setItem(key, JSON.stringify(recipe.missing_ingredients));
          } else sessionStorage.removeItem(key);
        } catch {}
      });
      if (recipe.cover_small_source_url) {
        try {
          const url = new URL(recipe.cover_small_source_url, location.href);
          if (url.protocol === 'https:' || url.protocol === 'http:') {
            const image = document.createElement('img');
            image.className = 'chat-recipe-thumbnail';
            image.alt = '';
            image.width = 56; image.height = 56;
            image.loading = 'lazy'; image.decoding = 'async';
            image.addEventListener('error', () => { image.hidden = true; });
            image.src = url.href;
            link.append(image);
          }
        } catch { /* Keep the recipe link available when the image URL is invalid. */ }
      }
      const label = document.createElement('span');
      label.textContent = recipe.name + (recipe.time ? ' · ' + recipe.time + '분' : ' · 레시피 보기');
      link.append(label);
      bubble.append(link);
      const status = recipe.coverage_percent != null ? (content.requested_ingredients?.length ? '지정 재료 포함 기준 보유율 ' : '재료 종류 보유율 ') + Number(recipe.coverage_percent).toFixed(2) + '% (' + recipe.owned_count + '/' + recipe.total_count + '종)' : content.ingredient_only_used ? '지정 재료 포함 · 보유율 미적용' : {complete:'재료 종류 충족',missing:'추가 재료 필요',unknown:'재료 확인 필요'}[recipe.ingredient_status];
      if (status) bubble.insertAdjacentHTML('beforeend','<p class="service-note">' + escapeText(status) +
        (recipe.missing_ingredients?.length ? ' · 부족한 재료: ' + escapeText(recipe.missing_ingredients.join(', ')) : '') +
        (recipe.uncertain_ingredients?.length ? ' · 확인 필요: ' + escapeText(recipe.uncertain_ingredients.join(', ')) : '') + '</p>');
    }
    if (content.unrecognized_inputs?.length) bubble.insertAdjacentHTML('beforeend','<p class="service-note">인식하지 못한 재료: ' + escapeText(content.unrecognized_inputs.join(', ')) + '</p>');
    if (content.notice && !recipeAnswer) bubble.insertAdjacentHTML('beforeend','<p class="service-note">' + escapeText(assistantDisplayText(content.notice)) + '</p>');
  }
  $('#conversation').append(entry);
  updateChatView();
  return entry;
}

async function loadConversation() {
  if (!activeFridge) return;
  const scope = authenticatedUser?.id + ':' + activeFridge;
  if (conversationScope !== scope) {
    resetConversation();
    conversationScope = scope;
  }
  const fridge = activeFridge;
  const userId = authenticatedUser?.id;
  const version = ++conversationVersion;
  conversationLoading = true;
  updateChatView();
  try {
    if (!await refreshConversationList()) return;
    if (fridge !== activeFridge || userId !== authenticatedUser?.id || version !== conversationVersion) return;
    const saved = sessionStorage.getItem(conversationStorageKey());
    const selected = saved === 'new' ? null : conversations.find(item => String(item.id) === saved) || conversations[0];
    if (selected) {
      const result = await api('/api/fridges/' + fridge + '/chat?conversationId=' + selected.id);
      if (fridge !== activeFridge || userId !== authenticatedUser?.id || version !== conversationVersion) return;
      activeConversationId = result.conversationId;
      saveConversationSelection();
      displayConversationMessages(result.items);
    } else {
      activeConversationId = null;
      $('#conversation').replaceChildren();
    }
    scrollChatToLatest();
  } finally {
    if (version === conversationVersion) { conversationLoading = false; setChatPending(false); }
  }
}

