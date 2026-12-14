"use strict";

// The activity screen uses the same conversation and execution path as the menus.
// Never mount another host inside the embedded conversation.
if (new URLSearchParams(location.search).get('chat_embed') !== '1') {
  const activityChat=document.createElement('div');
  activityChat.id='activity-chat';activityChat.hidden=true;
  activityChat.innerHTML=`
    <button type="button" class="activity-chat-fab" aria-label="채팅창 열기" aria-expanded="false" aria-controls="activity-composer">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6.5 4h11A2.5 2.5 0 0 1 20 6.5v7a2.5 2.5 0 0 1-2.5 2.5H11l-4.2 3.4c-.5.4-1.3 0-1.3-.6V16A2.5 2.5 0 0 1 4 13.5v-7A2.5 2.5 0 0 1 6.5 4Z"/><path class="dots" d="M8.5 10h.01M12 10h.01M15.5 10h.01"/></svg>
    </button>
    <div id="activity-composer" class="activity-composer" hidden>
      <button type="button" data-activity-voice aria-label="음성으로 말하기">♩</button>
      <button type="button" id="activity-chat-open" aria-controls="activity-chat-sheet">말하거나 입력하기</button>
      <span id="activity-chat-badge" hidden></span>
    </div>
    <dialog id="activity-chat-sheet" aria-labelledby="activity-chat-title" hidden>
      <header><h2 id="activity-chat-title">말로 기록하기</h2><button type="button" data-activity-close>닫기</button></header>
      <div id="activity-chat-log" aria-live="polite"></div>
      <div class="activity-chat-examples"><button type="button" data-example="냉장고에 어떤 재료가 있어?">냉장고 재료 확인</button><button type="button" data-example="보유 재료로 레시피 추천해줘">레시피 추천</button></div>
      <form id="activity-chat-form">
        <button type="button" data-activity-voice aria-label="음성으로 말하기">♩</button>
        <label class="sr-only" for="activity-chat-input">에이밀에게 물어보기</label>
        <input id="activity-chat-input" maxlength="500" autocomplete="off" placeholder="에이밀에게 물어보세요" disabled>
        <button type="submit" disabled>보내기</button>
      </form>
    </dialog>`;
  document.body.append(activityChat);
  const sheet=activityChat.querySelector('dialog'),fab=activityChat.querySelector('.activity-chat-fab');
  const composer=activityChat.querySelector('.activity-composer'),input=activityChat.querySelector('input');
  const refresh=()=>{
    if (!chatPending) loadConversation().catch(error=>notify(error.message));
    loadState().catch(error=>notify(error.message));
  };
  const host=window.mountUnifiedChatHost({surface:'home',sheet,log:document.getElementById('activity-chat-log'),
    form:document.getElementById('activity-chat-form'),input,badge:document.getElementById('activity-chat-badge'),onSettled:refresh});
  const close=()=>{host.stopVoice();if (sheet.open) sheet.close();sheet.hidden=true;};
  const open=()=>{sheet.hidden=false;if (!sheet.open) sheet.showModal();};
  const setComposerOpen=open=>{
    composer.hidden=!open;
    fab.setAttribute('aria-expanded',String(open));
    fab.setAttribute('aria-label',open?'채팅창 닫기':'채팅창 열기');
    if (!open) close();
  };
  fab.addEventListener('click',()=>setComposerOpen(composer.hidden));
  document.getElementById('activity-chat-open').addEventListener('click',open);
  activityChat.querySelector('[data-activity-close]').addEventListener('click',close);
  sheet.addEventListener('cancel',event=>{event.preventDefault();close();});
  sheet.addEventListener('click',event=>{if (event.target===sheet) {
    const box=sheet.getBoundingClientRect();
    if (event.clientX<box.left || event.clientX>box.right || event.clientY<box.top || event.clientY>box.bottom) close();
  }});
  for (const button of activityChat.querySelectorAll('[data-example]')) button.addEventListener('click',()=>{input.value=button.dataset.example;input.focus();});
  for (const button of activityChat.querySelectorAll('[data-activity-voice]')) {
    button.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21"/></svg>';
    button.addEventListener('click',()=>{open();host.voice();});
  }
  const placeFab=()=>{
    if (activityChat.hidden) return;
    const menu=menuTrigger.getBoundingClientRect();
    if (!menu.width) return;
    const viewport=document.documentElement;
    fab.style.right=`${Math.round(viewport.clientWidth-menu.left+10)}px`;
    fab.style.bottom=`${Math.round(viewport.clientHeight-menu.bottom+(menu.height-fab.offsetHeight)/2)}px`;
  };
  new ResizeObserver(placeFab).observe(menuTrigger);
  window.addEventListener('resize',placeFab);
  window.setActivityChatVisible=visible=>{
    activityChat.hidden=!visible;
    if (visible) requestAnimationFrame(placeFab);
    else setComposerOpen(false);
  };
  window.setActivityChatVisible(location.hash==='#timeline');
}
