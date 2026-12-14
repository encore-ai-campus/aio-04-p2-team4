"use strict";

let activeChatStream = null;
let chatRetryRequest = null;
const chatSendMarkup = form.querySelector('.send').innerHTML;

function updateChatSendButton() {
  const button = form.querySelector('.send');
  const stopping = activeChatStream && chatPending && !activeChatStream.finished;
  button.type = stopping ? 'button' : 'submit';
  button.disabled = stopping ? activeChatStream.stopRequested : chatPending || conversationLoading;
  button.setAttribute('aria-label', stopping ? '답변 생성 중지' : '보내기');
  button.title = stopping ? '답변 생성 중지' : '보내기';
  const state = stopping ? 'stop' : 'send';
  if (button.dataset.chatAction !== state) {
    button.dataset.chatAction = state;
    button.innerHTML = stopping ? '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><rect x="6" y="6" width="12" height="12" rx="2"/></svg>' : chatSendMarkup;
  }
  if (stopping && activeChatStream.stopRequested) button.setAttribute('aria-busy','true');
  else button.removeAttribute('aria-busy');
  if (typeof postUnifiedChatState==='function') postUnifiedChatState();
}

function abortChatStream() {
  activeChatStream?.controller.abort();
  activeChatStream = null;
  chatRetryRequest = null;
}

function currentChatStream(request) {
  return activeChatStream === request && request.version === conversationVersion &&
    request.fridge === activeFridge && request.user === authenticatedUser?.id;
}

function rememberStreamConversation(request, meta) {
  request.meta = meta;
  if (chatRetryRequest?.id===request.id) chatRetryRequest.boundConversation=meta.conversationId;
  activeConversationId = meta.conversationId;
  saveConversationSelection();
  const item = conversations.find(item => item.id === activeConversationId);
  if (item) { item.title = meta.conversationTitle; item.updated_at = new Date().toISOString(); }
  else conversations.unshift({id:activeConversationId,title:meta.conversationTitle,updated_at:new Date().toISOString()});
  renderConversationList();
}

function finishChatStream(request,result) {
  if (!currentChatStream(request) || request.finished) return;
  request.finished = true;
  if (!result.unconfirmed && chatRetryRequest?.id === request.id) chatRetryRequest = null;
  rememberStreamConversation(request,result);
  const scroller = $('#chat-scroll');
  const atBottom = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 80;
  const finalEntry = appendChat('assistant',result);
  if (request.assistant) request.assistant.replaceWith(finalEntry);
  request.assistant = finalEntry;
  if (result.inventoryAction) reconcileChatInventoryActions(result.inventoryAction);
  if (typeof chatDataChanged==='function') chatDataChanged(result);
  if (typeof reconcileDomainActions==='function') reconcileDomainActions(result);
  if (atBottom) scrollChatToLatest();
  if (result.inventoryChanged) refreshChatInventoryState(request).catch(error => notify(error.message));
}

async function requestChatStop(request, interrupted = false) {
  if (!request.meta || request.stopPromise || request.finished) return request.stopPromise;
  request.stopPromise = (async () => {
    try {
      const result = await api('/api/fridges/' + request.fridge + '/chat/streams/' + request.id + '/stop','POST',
        {visibleCharacters:Array.from(request.text).length,interrupted});
      if (currentChatStream(request)) finishChatStream(request,result);
    } catch (error) {
      if (currentChatStream(request)) {
        finishChatStream(request,{...request.meta,text:request.text,matches:[],status:'interrupted',
          unconfirmed:true,
          notice:'연결을 확인하지 못했어요. 저장된 답변은 대화 목록을 새로고침해 확인해 주세요.'});
      }
    } finally { request.controller.abort(); }
  })();
  return request.stopPromise;
}

function stopChatReply() {
  const request = activeChatStream;
  if (!request || request.finished || request.stopRequested) return;
  request.stopRequested = true;
  updateChatSendButton();
  $('#chat-status').textContent = '답변 생성을 중지하고 있어요…';
  if (request.meta) requestChatStop(request);
}

form.querySelector('.send').addEventListener('click', event => {
  if (!activeChatStream || !chatPending) return;
  event.preventDefault();
  stopChatReply();
});
addEventListener('pagehide', abortChatStream);

async function readChatEvents(response, handle) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  try {
    while (true) {
      const {value,done} = await reader.read();
      buffer += done ? decoder.decode() : decoder.decode(value,{stream:true});
      buffer = buffer.replace(/\r\n/g,'\n');
      let boundary;
      while ((boundary = buffer.indexOf('\n\n')) >= 0) {
        const block = buffer.slice(0,boundary); buffer = buffer.slice(boundary+2);
        let event = 'message'; const data = [];
        for (const line of block.split('\n')) {
          if (line.startsWith('event:')) event = line.slice(6).trim();
          if (line.startsWith('data:')) data.push(line.slice(5).trimStart());
        }
        if (data.length) await handle(event,JSON.parse(data.join('\n')));
      }
      if (done) break;
    }
  } finally { reader.releaseLock(); }
}

submitQuery = async function(value) {
  const query = value.trim(); if (!query || chatPending || conversationLoading) return;
  if (!authenticatedUser) { navigate('account'); showLogin(); notify('로그인하면 내 냉장고를 바탕으로 답변해 드려요.'); return; }
  if (location.hash !== '#chat') navigate('chat');
  const previous=chatRetryRequest;
  const retry=previous && previous.query===query && previous.fridge===activeFridge && previous.user===authenticatedUser.id &&
    (previous.initialConversation===activeConversationId || previous.boundConversation===activeConversationId);
  const requestId=retry ? previous.id : crypto.randomUUID();
  const initialConversation=retry ? previous.initialConversation : activeConversationId;
  chatRetryRequest=retry ? previous : {id:requestId,query,fridge:activeFridge,user:authenticatedUser.id,initialConversation};
  const request = {id:requestId,version:++conversationVersion,fridge:activeFridge,user:authenticatedUser.id,
    controller:new AbortController(),text:'',meta:null,assistant:null,finished:false,stopRequested:false,stopPromise:null};
  activeChatStream = request;
  const userEntry = appendChat('user',query);
  question.value = '';
  setChatPending(true); scrollChatToLatest(); question.focus({preventScroll:true});
  let failure = '';
  try {
    const path = '/api/fridges/' + request.fridge + '/chat/stream';
    const response = await fetch(featureApiPath(path),{method:'POST',credentials:'same-origin',signal:request.controller.signal,
      headers:{...featureAuthHeaders(),'Content-Type':'application/json','Accept':'text/event-stream','X-CSRF-Token':csrfToken},
      body:JSON.stringify({message:query,conversationId:initialConversation,newConversation:initialConversation===null,requestId:request.id,surface:new URLSearchParams(location.search).get('surface')||'home'})});
    if (!response.ok) throw apiResponseError(response.status,await response.json().catch(()=>({})),path);
    if (!response.headers.get('Content-Type')?.includes('text/event-stream') || !response.body) throw new Error('답변 연결을 확인하지 못했어요. 다시 시도해 주세요.');
    await readChatEvents(response,async (event,data) => {
      if (!currentChatStream(request) || request.finished) return;
      if (event === 'meta') {
        rememberStreamConversation(request,data);
        if (request.stopRequested) requestChatStop(request);
      } else if (event === 'delta' && !request.stopRequested) {
        const scroller = $('#chat-scroll');
        const atBottom = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 80;
        if (!request.assistant) {
          request.assistant = appendChat('assistant',{text:'',matches:[]});
          request.assistant.setAttribute('aria-busy','true');
          request.assistant.querySelector('.chat-bubble').setAttribute('aria-live','off');
        }
        request.text += data.text;
        request.assistant.querySelector('.chat-bubble p').textContent = assistantDisplayText(request.text);
        $('#chat-status').textContent = '에이밀이 답변을 작성하고 있어요…';
        if (atBottom) scrollChatToLatest();
      } else if (event === 'done') {
        if (request.stopRequested) await requestChatStop(request);
        else finishChatStream(request,data);
      } else if (event === 'error') throw new Error(data.message || '답변을 저장하지 못했어요.');
    });
    if (currentChatStream(request) && !request.finished) throw new Error('답변 연결이 끊겼어요.');
  } catch (error) {
    if (!currentChatStream(request) || request.finished) return;
    if (request.meta) {
      request.stopRequested = true;
      await requestChatStop(request,true);
    } else {
      userEntry.remove();
      if (!question.value.trim()) question.value = query;
      failure = error.name === 'AbortError' ? '질문 전송을 취소했어요.' :
        error instanceof TypeError ? '서버에 연결할 수 없습니다. 서버 실행 상태를 확인하고 다시 시도해 주세요.' : error.message;
      notify(assistantDisplayText(failure));
    }
  } finally {
    if (currentChatStream(request)) {
      activeChatStream = null;
      setChatPending(false);
      if (failure) { $('#chat-status').textContent=assistantDisplayText(failure); $('#chat-status').setAttribute('data-error',''); }
      else await refreshConversationList();
    }
  }
};
