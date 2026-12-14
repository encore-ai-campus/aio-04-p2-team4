"use strict";

// 기존 공통 채팅/음성 경로를 사용하며 등록 파서와 프롬프트는 변경하지 않습니다.
(() => {
  if (new URLSearchParams(location.search).get('chat_embed') === '1') return;
  const root = document.createElement('div');
  root.id = 'activity-chat';
  root.hidden = true;
  root.innerHTML = `
    <button type="button" class="activity-chat-fab" aria-label="냉장고 채팅창 열기" aria-expanded="false" aria-controls="activity-composer">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6.5 4h11A2.5 2.5 0 0 1 20 6.5v7a2.5 2.5 0 0 1-2.5 2.5H11l-4.2 3.4c-.5.4-1.3 0-1.3-.6V16A2.5 2.5 0 0 1 4 13.5v-7A2.5 2.5 0 0 1 6.5 4Z"/><path class="dots" d="M8.5 10h.01M12 10h.01M15.5 10h.01"/></svg>
    </button>
    <div id="activity-composer" class="activity-composer" hidden>
      <button type="button" data-fridge-voice aria-label="음성으로 말하기"></button>
      <button type="button" id="activity-chat-open" aria-controls="activity-chat-sheet">말하거나 입력하기</button>
      <span id="activity-chat-badge" hidden></span>
    </div>
    <dialog id="activity-chat-sheet" aria-labelledby="activity-chat-title" hidden>
      <header><h2 id="activity-chat-title">냉장고 도우미</h2><button type="button" data-fridge-chat-close>내리기</button></header>
      <div id="activity-chat-log" aria-live="polite"></div>
      <div class="activity-chat-examples">
        <button type="button" data-example="냉장고에 어떤 재료가 있어?">재고 확인</button>
        <button type="button" data-example="토마토 2개를 냉장고에 등록해줘">재료 등록</button>
        <button type="button" data-example="먼저 먹을 재료 알려줘">소비기한 확인</button>
      </div>
      <form id="activity-chat-form">
        <button type="button" data-fridge-voice aria-label="음성으로 말하기"></button>
        <label class="sr-only" for="activity-chat-input">냉장고에 대해 물어보기</label>
        <input id="activity-chat-input" maxlength="500" autocomplete="off" placeholder="예: 토마토 2개를 냉장고에 등록해줘" disabled>
        <button type="submit" disabled>보내기</button>
      </form>
    </dialog>`;
  document.body.append(root);
  const sheet = root.querySelector('dialog');
  const fab = root.querySelector('.activity-chat-fab');
  const composer = root.querySelector('.activity-composer');
  const input = root.querySelector('input');
  const isFridge = () => location.hash === '#fridge' && !document.getElementById('panel').hidden;
  const host = window.mountUnifiedChatHost({
    surface: 'home', sheet, log: root.querySelector('#activity-chat-log'),
    form: root.querySelector('form'), input, badge: root.querySelector('#activity-chat-badge'),
    onSettled: () => {
      if (isFridge() && !document.querySelector('#panel-body dialog[open]')) fridgeRoute.render();
    }
  });
  if (!host) { root.remove(); return; }
  const close = () => { host.stopVoice(); if (sheet.open) sheet.close(); sheet.hidden = true; };
  const open = () => { sheet.hidden = false; if (!sheet.open) sheet.showModal(); };
  const setComposerOpen = visible => {
    composer.hidden = !visible;
    fab.setAttribute('aria-expanded', String(visible));
    fab.setAttribute('aria-label', visible ? '냉장고 채팅창 닫기' : '냉장고 채팅창 열기');
    if (!visible) close();
  };
  fab.addEventListener('click', () => setComposerOpen(composer.hidden));
  root.querySelector('#activity-chat-open').addEventListener('click', open);
  root.querySelector('[data-fridge-chat-close]').addEventListener('click', close);
  sheet.addEventListener('cancel', event => { event.preventDefault(); close(); });
  sheet.addEventListener('click', event => {
    if (event.target !== sheet) return;
    const box = sheet.getBoundingClientRect();
    if (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom) close();
  });
  root.querySelectorAll('[data-example]').forEach(button => button.addEventListener('click', () => {
    input.value = button.dataset.example; input.focus();
  }));
  root.querySelectorAll('[data-fridge-voice]').forEach(button => {
    // 공통 CSS의 마이크 버튼 스타일을 재사용합니다.
    button.setAttribute('data-activity-voice', '');
    button.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21"/></svg>';
    button.addEventListener('click', () => { open(); host.voice(); });
  });
  const menu = document.getElementById('open-menu');
  const placeFab = () => {
    if (root.hidden || !menu) return;
    const rect = menu.getBoundingClientRect();
    if (!rect.width) return;
    fab.style.right = Math.round(document.documentElement.clientWidth - rect.left + 10) + 'px';
    fab.style.bottom = Math.round(document.documentElement.clientHeight - rect.bottom + (rect.height - fab.offsetHeight) / 2) + 'px';
  };
  const updateVisible = () => {
    const visible = isFridge();
    if (visible === !root.hidden) return;
    root.hidden = !visible;
    if (visible) requestAnimationFrame(placeFab);
    else setComposerOpen(false);
  };
  if (menu && window.ResizeObserver) new ResizeObserver(placeFab).observe(menu);
  window.addEventListener('resize', placeFab);
  window.addEventListener('hashchange', updateVisible);
  window.addEventListener('popstate', updateVisible);
  window.addEventListener('pageshow', updateVisible);
  // 냉장고 내부 이동은 pushState를 사용하므로 hashchange 외에 화면 교체도 관찰합니다.
  new MutationObserver(updateVisible).observe(document.getElementById('panel'), { attributes: true, attributeFilter: ['hidden'] });
  new MutationObserver(updateVisible).observe(document.getElementById('panel-body'), { childList: true });
  updateVisible();
})();
