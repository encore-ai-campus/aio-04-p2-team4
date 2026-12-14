// 에이밀 장보기 화면: 살 것 / 구매 기록 / 말로 기록 (마트 구분 없음)
// 모든 값은 textContent로 넣습니다(HTML 해석 안 함). 쇼핑몰과 연결되지 않으며 에이밀 기록만 다룹니다.
(() => {
  'use strict';

  const API = '/api/shopping';
  const $ = (id) => document.getElementById(id);

  const state = { items: [], history: null, tab: 'buy', month: monthOf(new Date()), pending: 0,
    selecting: false, selected: new Set(), requestIds: new Map(), buying: false, deleting: false };
  const batchBusy = () => state.buying || state.deleting;

  // ---------- 공통 ----------
  function el(tag, attrs = {}, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) {
      if (value === null || value === undefined || value === false) continue;
      if (key === 'class') node.className = value;
      else if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
      else node.setAttribute(key, value === true ? '' : value);
    }
    for (const child of children.flat()) {
      if (child === null || child === undefined || child === false || child === '') continue;
      node.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
    return node;
  }

  async function api(path, options = {}) {
    const init = { method: options.method || 'GET', headers: {} };
    if (options.body !== undefined) {
      init.headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(options.body);
    }
    const res = await fetch(path, init);
    if (res.status === 401) {  // 로그인 만료: 로그인 화면으로 갔다가 이 화면으로 돌아옴
      location.href = '/api/profile/screen?next=' + encodeURIComponent(location.pathname + location.search);
      throw new Error('로그인이 필요해요.');
    }
    if (res.status === 204) return null;
    const data = await res.json().catch(() => null);
    if (!res.ok) {
      let detail = data && data.detail;
      if (Array.isArray(detail)) detail = detail.map((d) => String(d.msg).replace(/^Value error, /, '')).join(' ');
      throw new Error(detail || `요청을 처리하지 못했어요 (${res.status})`);
    }
    return data;
  }

  const fmt = (n) => (Number.isInteger(n) ? String(n) : String(Math.round(n * 100) / 100));
  const qty = (n, unit) => `${fmt(n)}${unit}`;
  const uid = () => (crypto.randomUUID ? crypto.randomUUID().replace(/-/g, '') : `${Date.now()}${Math.random().toString(16).slice(2)}`);
  function monthOf(d) { return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`; }
  function todayISO() { const d = new Date(); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 10); }
  const fail = (msg, text) => { msg.textContent = text; msg.classList.add('error'); };

  function loadUI() {
    if (location.hash === '#history') state.tab = 'history';
  }

  // ---------- 토스트 ----------
  let toastTimer = null;
  function toast(text, undo) {
    $('toast-text').textContent = text;
    const btn = $('toast-undo');
    btn.hidden = !undo;
    btn.disabled = false;
    btn.onclick = undo ? async () => { btn.disabled = true; hideToast(); await undo(); } : null;
    $('toast').hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(hideToast, undo ? 8000 : 3500);
  }
  function hideToast() { $('toast').hidden = true; }

  async function undoPurchase(expenseId) {
    try {
      await api(`${API}/purchases/${expenseId}/cancel`, { method: 'POST' });
      toast('구매 기록을 취소했어요. 살 것 수량을 되돌렸어요.');
    } catch (e) { toast(e.message); }
    await refresh();
  }
  function purchaseDone(expense) {
    toast(`${expense.item_name} ${qty(expense.quantity, expense.unit)} 구매 완료`, () => undoPurchase(expense.id));
  }

  // ---------- 모달 ----------
  let activeSheet = null;
  let lastFocus = null;
  let deleteFromDetails = false;
  function openSheet(id) {
    const sheet = $(id);
    if (activeSheet === sheet) return;
    if (activeSheet) activeSheet.hidden = true;
    else lastFocus = document.activeElement;
    activeSheet = sheet;
    sheet.hidden = false;
    $('scrim').hidden = false;
    const chatOpen = id === 'chat-sheet';
    $('composer').hidden = chatOpen;
    $('composer-open').setAttribute('aria-expanded', String(chatOpen));
    const first = chatOpen ? $('chat-input') : sheet.querySelector('form input:not([type="hidden"]), form select')
      || sheet.querySelector('.sheet-body button:not(:disabled)');
    (first || sheet.querySelector('[data-close]')).focus({ preventScroll: true });
  }
  function closeSheets(silent) {
    if (!activeSheet) return;
    if (!silent && state.deleting && activeSheet.id === 'delete-sheet') return;
    if (!silent && activeSheet.id === 'delete-sheet' && deleteFromDetails) {
      deleteFromDetails = false;
      openSheet('item-sheet');
      $('item-body').querySelector('.dv-quiet').focus();
      return;
    }
    const chatWasOpen = activeSheet.id === 'chat-sheet';
    activeSheet.hidden = true;
    activeSheet = null;
    deleteFromDetails = false;
    $('scrim').hidden = true;
    $('composer').hidden = false;
    $('composer-open').setAttribute('aria-expanded', 'false');
    if (chatWasOpen && !silent && state.pending > 0) toast(`대화창을 내렸어요. 확인 대기 ${state.pending}건은 그대로 남아 있어요.`);
    if (!silent && lastFocus && document.contains(lastFocus)) lastFocus.focus();
  }
  document.addEventListener('click', (e) => { if (e.target.closest('[data-close]')) closeSheets(); });
  $('scrim').addEventListener('click', () => closeSheets());
  document.addEventListener('keydown', (e) => {
    if (!activeSheet) return;
    if (e.key === 'Escape') {
      e.preventDefault();
      closeSheets();
    }
    if (e.key !== 'Tab') return;
    const controls = [...activeSheet.querySelectorAll('button, input, select, textarea, a[href]')]
      .filter((node) => !node.disabled && node.tabIndex >= 0 && node.getClientRects().length);
    const first = controls[0], last = controls.at(-1);
    if (!first || !activeSheet.contains(document.activeElement) || document.activeElement === (e.shiftKey ? first : last)) {
      e.preventDefault();
      (e.shiftKey ? last : first)?.focus();
    }
  });

  // ---------- 데이터 ----------
  async function refresh() {
    const list = await api(`${API}/items`);
    state.items = list.items;
    state.selected = new Set([...state.selected].filter((id) => state.items.some((i) => i.id === id && !i.done && !i.on_hold)));
    renderBuy();
    if (state.tab === 'history') await loadHistory();
  }
  window.addEventListener('pageshow',event=>{
    if (event.persisted) refresh().catch(error=>toast(error.message));
  });

  // ---------- 탭 / 필터 ----------
  function setTab(tab, animate = false) {
    const changed = state.tab !== tab;
    state.tab = tab;
    const buy = tab === 'buy';
    if (buy && location.hash === '#history') window.history.replaceState(null, '', location.pathname + location.search);
    $('page-title-text').textContent = buy ? '장보기' : '구매 기록';
    $('view-link-text').textContent = buy ? '구매 기록' : '장보기';
    $('view-history-icon').toggleAttribute('hidden', !buy);
    $('view-shopping-icon').toggleAttribute('hidden', buy);
    $('shopping-list-tools').hidden = !buy;
    $('open-auto-settings').hidden = !buy;
    if (!buy) setSelecting(false);
    updateBatchBar();
    if (animate && changed) {
      const panel = $(buy ? 'panel-buy' : 'panel-history');
      panel.classList.remove('slide-from-right', 'slide-from-left');
      void panel.offsetWidth; // 애니메이션 다시 시작
      panel.classList.add(buy ? 'slide-from-left' : 'slide-from-right');
    }
    $('panel-buy').hidden = !buy;
    $('panel-history').hidden = buy;
    if (!buy) loadHistory();
  }
  $('view-link').addEventListener('click', () => setTab(state.tab === 'buy' ? 'history' : 'buy', true));
  ['panel-buy', 'panel-history'].forEach((id) => $(id).addEventListener('animationend', (e) => e.currentTarget.classList.remove('slide-from-right', 'slide-from-left')));



  // ---------- 살 것 ----------
  function cartText(i) {
    const parts = [];
    if (i.cart_qty <= 0) parts.push('아직 담지 않음');
    else if (i.to_add_to_cart > 0) parts.push(`장바구니에 담음 ${qty(i.cart_qty, i.unit)} · ${qty(i.to_add_to_cart, i.unit)} 더 담기`);
    else parts.push(`${qty(i.remaining_to_buy, i.unit)} 모두 담음 · 구매 기록 전`);
    if (i.purchased_qty > 0) parts.push(`${qty(i.purchased_qty, i.unit)} 구매함`);
    return parts.join(' · ');
  }

  function updateBatchBar() {
    $('batch-bar').hidden = state.tab !== 'buy' || !state.selecting || state.selected.size === 0;
    $('batch-count').textContent = `${state.selected.size}개 체크함`;
    $('batch-purchase').disabled = batchBusy();
    $('batch-delete').disabled = batchBusy();
    $('select-items').disabled = batchBusy();
  }

  function setSelecting(selecting) {
    state.selecting = selecting;
    $('select-items').setAttribute('aria-pressed', String(selecting));
    $('buy-groups').classList.toggle('is-selecting', selecting);
    if (!selecting) {
      state.selected.clear();
      $('buy-groups').querySelectorAll('.item-select:checked').forEach((checkbox) => { checkbox.checked = false; });
    }
    updateBatchBar();
  }
  $('select-items').addEventListener('click', () => setSelecting(!state.selecting));


  function itemCheckbox(i) {
    return el('label', { class: 'item-selection' },
      el('input', { type: 'checkbox', class: 'item-select', checked: state.selected.has(i.id), disabled: batchBusy(),
        'aria-label': `${i.name} 선택`, onchange: () => {
          if (state.selected.has(i.id)) state.selected.delete(i.id);
          else {
            state.selected.add(i.id);
            if (!state.requestIds.has(i.id)) state.requestIds.set(i.id, uid()); // 같은 체크로 두 번 눌러도 한 번만 기록
          }
          updateBatchBar();
        } }));
  }

  let openRow = null;
  function setItemActions(row, open) {
    if (open && openRow && openRow !== row) setItemActions(openRow, false);
    row.classList.toggle('is-open', open);
    row.querySelector('.item-toggle').setAttribute('aria-expanded', String(open));
    row.querySelector('.item-actions').inert = !open;
    openRow = open ? row : null;
  }

  function bindItemSwipe(row, face, actions) {
    let drag = null;
    let suppressClick = false;
    face.addEventListener('pointerdown', (event) => {
      if (!event.isPrimary || event.button !== 0 || event.target.closest('.item-selection')) return;
      suppressClick = false;
      if (openRow && openRow !== row) setItemActions(openRow, false);
      drag = { id: event.pointerId, x: event.clientX, y: event.clientY, open: openRow === row };
    });
    face.addEventListener('pointermove', (event) => {
      if (drag?.id !== event.pointerId) return;
      const dx = event.clientX - drag.x;
      const dy = event.clientY - drag.y;
      if (!drag.active) {
        if (Math.max(Math.abs(dx), Math.abs(dy)) < 8) return;
        if (Math.abs(dy) >= Math.abs(dx) || (!drag.open && dx > 0)) { drag = null; return; }
        drag.active = true;
        if (event.pointerType === 'mouse') face.setPointerCapture(event.pointerId);
        row.classList.add('is-dragging');
      }
      const width = actions.offsetWidth;
      const offset = Math.max(-width, Math.min(0, (drag.open ? -width : 0) + dx));
      face.style.setProperty('--item-drag-offset', `${offset}px`);
    });
    function finishDrag(event) {
      if (drag?.id !== event.pointerId) return;
      if (drag.active) {
        const dx = event.clientX - drag.x;
        const open = event.type === 'pointerup' ? (drag.open ? dx < 38 : dx <= -38) : drag.open;
        setItemActions(row, open);
        row.classList.remove('is-dragging');
        face.style.removeProperty('--item-drag-offset');
        suppressClick = true;
      }
      drag = null;
    }
    face.addEventListener('pointerup', finishDrag);
    face.addEventListener('pointercancel', finishDrag);
    face.addEventListener('lostpointercapture', finishDrag);
    face.addEventListener('pointerleave', (event) => {
      if (drag?.id === event.pointerId && !drag.active) drag = null;
    });
    face.addEventListener('click', (event) => {
      if (!event.detail || !suppressClick) return;
      event.preventDefault();
      event.stopPropagation();
    }, true);
  }

  function itemCard(i, auto = false) {
    const need = i.remaining_to_buy;
    const difference = i.cart_qty > 0 && i.cart_qty !== need
      ? i.cart_qty < need ? `${qty(need - i.cart_qty, i.unit)} 부족` : `${qty(i.cart_qty - need, i.unit)} 초과`
      : '';
    const row = el('div', { class: 'item-row' });
    const toggle = el('button', { type: 'button', class: 'item-toggle', 'aria-label': `${i.name} 관리`,
      'aria-expanded': 'false', onclick: () => setItemActions(row, openRow !== row) }, '···');
    const face = el('div', { class: 'item-face' },
      itemCheckbox(i),
      el('button', {
        type: 'button', class: 'item-card', onclick: () => openQty(i.id),
        'aria-label': `${i.name}, 살 수량 ${qty(need, i.unit)}, ${cartText(i)}`,
      },
        el('span', { class: 'item-main' },
          el('span', { class: 'item-name' }, i.name, i.source === 'auto' ? el('span', { class: 'auto-mark' }, '자동 추가') : null),
          auto ? el('span', { class: 'auto-why' }, autoReason(i)) : null),
        el('span', { class: 'item-amount' },
          el('span', { class: 'item-quantity' }, qty(need, i.unit)),
          i.cart_qty > 0 ? el('span', { class: 'item-sub' }, `장바구니 ${qty(i.cart_qty, i.unit)}`) : null,
          difference ? el('span', { class: 'cart-warning' }, `수량 차이 · ${difference}`) : null)),
      toggle,
      auto ? el('div', { class: 'auto-acts' },
        el('button', { type: 'button', 'aria-label': `${i.name} 빼기`, onclick: () => openAutoDrop(i) }, '빼기')) : null);
    function runAction(action) {
      setItemActions(row, false);
      toggle.focus({ preventScroll: true });
      action();
    }
    const actions = el('div', { class: 'item-actions', inert: true },
      el('button', { type: 'button', onclick: () => runAction(() => openQty(i.id)) }, '수량 수정'),
      el('button', { type: 'button', class: 'item-delete', onclick: () => runAction(() => openDelete(i)) }, '삭제'));
    row.append(face, actions);
    bindItemSwipe(row, face, actions);
    row.addEventListener('keydown', (event) => {
      if (event.key !== 'Escape' || openRow !== row) return;
      setItemActions(row, false);
      toggle.focus();
    });
    return row;
  }

  // ---------- 자동 추가 (규칙으로 넣은 품목) ----------
  // 자동으로 넣은 품목은 맨 위에 따로 모음 (이유와 '빼기' 버튼 표시)
  const isNewAuto = (i) => i.source === 'auto';
  function autoReason(i) {
    if (i.memo === '필수 품목 소진') return '필수품이 다 떨어졌어요';
    const repeat = /^(\d+)회 반복 구매 재료 소진$/.exec(i.memo || '');
    return repeat ? `${repeat[1]}번 산 재료가 다 떨어졌어요` : '냉장고에서 다 떨어졌어요';
  }
  function autoGroup(list) {
    return el('section', { class: 'group auto-group' },
      el('div', { class: 'group-head' },
        el('h2', { class: 'auto-head' }, '자동으로 넣은 품목'),
        el('span', { class: 'group-count' }, `${list.length}개 품목`)),
      el('p', { class: 'auto-note' }, '냉장고에서 다 떨어진 재료예요. 필요 없으면 빼 주세요.'),
      list.map((item) => itemCard(item, true)));
  }

  function listGroup(list) {
    return el('section', { class: 'group' },
      el('div', { class: 'group-head' },
        el('h2', { class: 'group-title' }, '살 것'),
        el('span', { class: 'group-count' }, `${list.length}개 품목`)),
      list.map((item) => itemCard(item)));
  }

  function openAutoSheet(title, ...body) {
    $('auto-title').textContent = title;
    $('auto-body').replaceChildren(...body);
    hideToast();
    openSheet('auto-sheet');
  }
  const autoChoice = (title, sub, run) => el('button', { type: 'button', class: 'auto-choice', onclick: () => runAuto(run) }, el('b', {}, title), sub ? el('span', {}, sub) : null);
  // 시트를 닫고 실행 → 목록 새로 고침 → 결과와 실행 취소 안내. 실행 취소가 실패해도 알려 줌
  async function runAuto(run) {
    closeSheets(true);
    let done = null;
    try { done = await run(); } catch (e) { toast(e.message); }
    await refresh().catch((e) => toast(e.message));
    if (done) toast(done.text, done.undo && (async () => {
      try { await done.undo(); } catch (e) { toast(e.message); }
      await refresh().catch((e) => toast(e.message));
    }));
  }


  // 지운 품목 되살리기: 같은 값으로 다시 추가 (구매 기록이 있는 품목은 구매 수량을 되살릴 수 없어 실행 취소를 주지 않음)
  async function restoreItem(i) {
    const { item, created } = await api(`${API}/items`, { method: 'POST', body: { name: i.name, planned_qty: i.planned_qty, unit: i.unit, url: i.url, memo: i.memo, source: i.source, ingredient_name: i.ingredient_name } });
    if (created && (i.cart_qty > 0 || i.on_hold)) await api(`${API}/items/${item.id}`, { method: 'PATCH', body: { cart_qty: i.cart_qty, on_hold: i.on_hold } });
  }
  const deleteItem = (id) => api(`${API}/items/${id}`, { method: 'DELETE' });
  function openAutoDrop(i) {
    const undoable = !(i.purchased_qty > 0);
    const exclusion = `${API}/auto/exclusions`;
    openAutoSheet(`${i.name} 빼기`,
      autoChoice('이번만 빼기', '다음에 또 떨어지면 다시 넣어요', async () => {
        await deleteItem(i.id);
        return { text: `${i.name} 뺐어요.`, undo: undoable && (() => restoreItem(i)) };
      }),
      autoChoice('앞으로도 넣지 않기', '자동 추가 설정에서 되돌릴 수 있어요', async () => {
        await api(exclusion, { method: 'POST', body: { name: i.name } });
        await deleteItem(i.id);
        return { text: `앞으로 ${i.name} 자동 추가 안 해요.`, undo: undoable && (async () => {
          await api(`${exclusion}/${encodeURIComponent(i.name)}`, { method: 'DELETE' });
          await restoreItem(i);
        }) };
      }));
  }

  async function openAutoSettings() {
    openAutoSheet('자동 추가 설정', el('p', { class: 'auto-empty' }, '불러오는 중이에요'));
    try { renderAutoSettings(await api(`${API}/auto/rules`)); }
    catch (e) { $('auto-body').replaceChildren(el('p', { class: 'auto-empty' }, e.message)); }
  }
  function renderAutoSettings(rules) {
    const rows = rules.excluded_items.map((name) => {
      const allow = el('button', { type: 'button', 'aria-label': `${name} 다시 허용` }, '다시 허용');
      allow.addEventListener('click', async () => {
        allow.disabled = true;
        try {
          await api(`${API}/auto/exclusions/${encodeURIComponent(name)}`, { method: 'DELETE' });
          renderAutoSettings({ ...rules, excluded_items: rules.excluded_items.filter((n) => n !== name) });
        } catch (e) { toast(e.message); allow.disabled = false; }
      });
      return el('div', { class: 'auto-excluded' }, el('span', {}, name), allow);
    });
    $('auto-body').replaceChildren(
      el('h3', { class: 'auto-subtitle' }, '이럴 때 장보기에 넣어요'),
      el('ul', { class: 'auto-rules' },
        el('li', {}, el('b', {}, '필수품'), ` ${rules.essential_items.join('·')} 중 떨어진 것이 있을 때`),
        el('li', {}, el('b', {}, '자주 쓰는 재료'), ` ${rules.repeat_threshold}번 이상 산 재료가 떨어졌을 때`)),
      el('h3', { class: 'auto-subtitle' }, '넣지 않는 품목'),
      ...(rows.length ? rows : [el('p', { class: 'auto-empty' }, '제외한 품목이 없어요.')]));
  }
  $('open-auto-settings').addEventListener('click', openAutoSettings);

  function renderBuy() {
    const items = state.items;
    const buy = items.filter((i) => !i.done && !i.on_hold);
    const hold = items.filter((i) => !i.done && i.on_hold);

    const groups = [];
    if (!buy.length) {
      groups.push(el('p', { class: 'empty' }, hold.length ? '살 것이 없어요. 보류한 품목은 아래에 있어요.' : '살 것이 없어요. 말하거나 직접 추가해 보세요.'));
    }
    const autos = buy.filter(isNewAuto);
    if (autos.length) groups.push(autoGroup(autos));
    const rest = buy.filter((i) => !isNewAuto(i));
    if (rest.length) groups.push(listGroup(rest));
    openRow = null;
    $('buy-groups').replaceChildren(...groups);
    updateBatchBar();

    $('hold-section').hidden = !hold.length;
    $('hold-count').textContent = String(hold.length);
    $('hold-list').replaceChildren(...hold.map((i) => el('div', { class: 'hold-card' },
      el('button', { type: 'button', class: 'open', onclick: () => openItem(i.id), 'aria-label': `${i.name} 상세 보기 (보류 중)` },
        el('span', { class: 'item-name' }, i.name),
        el('span', { class: 'item-sub' }, `나중에 구매 · ${qty(i.remaining_to_buy, i.unit)}`)),
      el('button', { type: 'button', class: 'restore', onclick: () => setHold(i, false) }, '다시 목록에 넣기'))));
  }

  // 체크한 품목을 남은 수량 전부 구매 완료로 기록 → 구매 기록 탭으로 이동. 금액은 '금액 미입력'(구매 기록에서 입력)
  async function buyItems(ids) {
    if (batchBusy()) return;
    const items = state.items.filter((i) => ids.includes(i.id) && !i.done && !i.on_hold);
    if (!items.length) return;
    state.buying = true;
    renderBuy();
    const done = [];
    let error = null;
    for (const i of items) {
      if (!state.requestIds.has(i.id)) state.requestIds.set(i.id, uid());
      try {
        const expense = await api(`${API}/items/${i.id}/purchases`, { method: 'POST', body: {
          request_id: state.requestIds.get(i.id), quantity: i.remaining_to_buy, amount: null, purchased_on: todayISO(),
        } });
        done.push(expense);
        state.selected.delete(i.id);
        state.requestIds.delete(i.id);
      } catch (e) { error = e; break; }
    }
    state.buying = false;
    await refresh();
    const undo = done.length ? async () => {
      for (const e of done) { try { await api(`${API}/purchases/${e.id}/cancel`, { method: 'POST' }); } catch { /* 이미 취소됨 */ } }
      toast(`구매 기록 ${done.length}건을 취소하고 살 것으로 되돌렸어요.`);
      await refresh();
    } : null;
    const what = done.length === 1 ? `${done[0].item_name} ${qty(done[0].quantity, done[0].unit)}을(를)` : `${done.length}개 품목을`;
    if (error) toast(`${done.length ? `${what} 구매 기록으로 옮겼어요. ` : ''}처리하지 못한 품목이 있어요: ${error.message}`, undo);
    else toast(`${what} 구매 기록으로 옮겼어요. 금액은 구매 기록에서 입력할 수 있어요.`, undo);
  }
  $('batch-purchase').addEventListener('click', () => buyItems([...state.selected]));

  $('batch-delete').addEventListener('click', () => {
    if (batchBusy()) return;
    const items = state.items.filter((item) => state.selected.has(item.id) && !item.done && !item.on_hold);
    if (!items.length) return;
    const list = el('ul', { class: 'delete-items' }, items.map((item) => el('li', {}, `${item.name} · ${qty(item.remaining_to_buy, item.unit)}`)));
    const note = items.some((item) => item.source === 'auto')
      ? '이미 기록한 구매는 남아요. 자동 추가 품목은 다음에 재료가 떨어지면 다시 추가될 수 있어요.'
      : '이미 기록한 구매는 남아요.';
    openDeleteConfirmation(`선택한 품목 ${items.length}개를 삭제하시겠습니까?`, note, async (event) => {
      state.deleting = true;
      const button = event.currentTarget;
      for (const control of button.parentElement.querySelectorAll('button')) control.disabled = true;
      button.textContent = '삭제 중…';
      $('delete-sheet').setAttribute('aria-busy', 'true');
      updateBatchBar();

      const deleted = new Set();
      for (const item of items) {
        try {
          await deleteItem(item.id);
          deleted.add(item.id);
          state.selected.delete(item.id);
          state.requestIds.delete(item.id);
        } catch { /* 삭제에 실패한 품목은 선택 상태를 유지합니다. */ }
      }
      state.items = state.items.filter((item) => !deleted.has(item.id));
      let message = `${deleted.size}개 품목을 삭제했어요.`;
      if (deleted.size < items.length) message = `${deleted.size}개 삭제 · ${items.length - deleted.size}개 삭제하지 못했어요.`;
      try { await refresh(); }
      catch { message += ' 목록을 새로 불러오지 못했어요.'; }

      state.deleting = false;
      $('delete-sheet').removeAttribute('aria-busy');
      closeSheets(true);
      renderBuy();
      ($('batch-bar').hidden ? $('select-items') : $('batch-delete')).focus({ preventScroll: true });
      toast(message);
    }, list);
  });

  async function setHold(item, onHold) {
    closeSheets(true);
    try {
      await api(`${API}/items/${item.id}`, { method: 'PATCH', body: { on_hold: onHold } });
      toast(onHold ? `${item.name} 보류 · 살 것 맨 아래로 옮겼어요.` : `${item.name}을(를) 다시 살 것에 넣었어요.`,
        async () => { await api(`${API}/items/${item.id}`, { method: 'PATCH', body: { on_hold: !onHold } }); await refresh(); });
    } catch (e) { toast(e.message); }
    await refresh();
  }

  // ---------- 수량만 바꾸기 ----------
  // 화면에 보이는 '살 수량'(남은 구매)을 바꿈. 계획 = 이미 산 수량 + 살 수량이므로 구매 기록은 그대로
  let qtyItem = null;
  function openQty(id) {
    qtyItem = state.items.find((x) => x.id === id);
    if (!qtyItem) return;
    $('qty-title').textContent = qtyItem.name;
    $('qty-site').textContent = qtyItem.purchased_qty > 0 ? `이미 ${qty(qtyItem.purchased_qty, qtyItem.unit)} 샀어요` : '';
    $('qty-unit').textContent = qtyItem.unit;
    setQtyInput(qtyItem.remaining_to_buy);
    $('qty-form').querySelector('[type=submit]').disabled = false;
    hideToast();
    openSheet('qty-sheet');
  }
  function setQtyInput(value) {
    $('qty-input').value = fmt(value);
    $('qty-minus').disabled = value <= 1;
    $('qty-msg').textContent = '';
    $('qty-msg').classList.remove('error');
  }
  const qtyValue = () => Math.round(Number($('qty-input').value) * 100) / 100;
  $('qty-minus').addEventListener('click', () => setQtyInput(Math.max(1, (qtyValue() || 1) - 1)));
  $('qty-plus').addEventListener('click', () => setQtyInput((qtyValue() || 0) + 1));
  $('qty-input').addEventListener('input', () => { $('qty-minus').disabled = !(qtyValue() > 1); $('qty-msg').textContent = ''; });
  $('qty-more').addEventListener('click', () => openItem(qtyItem.id));
  $('qty-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const i = qtyItem, value = qtyValue(), msg = $('qty-msg');
    if (!(value > 0)) return fail(msg, '수량을 0보다 크게 입력해 주세요. 안 살 품목은 아래에서 보류하거나 삭제할 수 있어요.');
    if (value === i.remaining_to_buy) return closeSheets();
    const button = e.currentTarget.querySelector('[type=submit]');
    const save = (planned) => api(`${API}/items/${i.id}`, { method: 'PATCH', body: { planned_qty: planned } });
    button.disabled = true;
    try { await save(Math.round((i.purchased_qty + value) * 100) / 100); }
    catch (err) { button.disabled = false; return fail(msg, err.message); }
    closeSheets(true);
    await refresh().catch((err) => toast(err.message));
    toast(`${i.name} ${qty(value, i.unit)}로 바꿨어요.`, async () => {
      try { await save(i.planned_qty); await refresh(); } catch (err) { toast(err.message); }
    });
  });

  // ---------- 품목 상세 ----------
  // 선 아이콘 (stroke=currentColor, 앱 아이콘 톤과 같은 둥근 선)
  const ICONS = {
    chevron: 'm6 9 6 6 6-6',
    cart: 'M3 4h2.5l2.2 10.2a1.5 1.5 0 0 0 1.5 1.2h8.3a1.5 1.5 0 0 0 1.4-1.1L20.5 8H6.4M9.5 20h.01M17 20h.01',
    check: 'M20 6 9 17l-5-5',
    pause: 'M9 5v14M15 5v14',
    play: 'M7 5l11 7-11 7z',
    pencil: 'M17 3a2.1 2.1 0 0 1 3 3L8 18l-4 1 1-4z',
    trash: 'M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12M9 7V4h6v3',
  };
  function icon(name) {
    const NS = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(NS, 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('aria-hidden', 'true');
    svg.setAttribute('class', 'dv-icon');
    const path = document.createElementNS(NS, 'path');
    path.setAttribute('d', ICONS[name]);
    svg.append(path);
    return svg;
  }

  // 「한눈에 보기」 상세 시트.
  // 장바구니 기록은 사용자가 에이밀에 직접 적은 값(쇼핑몰 장바구니 아님). 구매를 기록하면 산 만큼 장바구니 기록이 줄어드므로
  // 게이지·'더 담기'는 아직 살 수량(남은 구매 = 계획 − 구매 완료) 기준입니다. 구매 전이면 남은 구매 = 계획.
  function openItem(id) {
    if (!state.items.some((x) => x.id === id)) return;
    renderItemSheet(id);
    openSheet('item-sheet');
  }

  function renderItemSheet(id, focusKey) {
    const i = state.items.find((x) => x.id === id);
    if (!i) { closeSheets(true); return; }
    $('item-title').textContent = i.name;
    $('item-site').textContent = i.on_hold ? '보류 중' : '';

    const need = Math.max(i.remaining_to_buy, 0); // 남은 구매 (음수 없음)
    const cart = Math.max(i.cart_qty, 0);
    const more = Math.max(i.to_add_to_cart, 0); // 더 담기 (음수 없음)
    const over = Math.max(Math.round((cart - need) * 100) / 100, 0); // 계획보다 많이 담은 양
    const ratio = need > 0 ? Math.min(cart / need, 1) : 1;
    const base = i.purchased_qty > 0 ? `남은 구매 ${qty(need, i.unit)}` : `계획 ${qty(i.planned_qty, i.unit)}`;

    let label; let headline; let hint;
    if (need <= 0) {
      label = `계획 ${qty(i.planned_qty, i.unit)}`;
      headline = '모두 구매했어요';
      hint = `구매 완료 ${qty(i.purchased_qty, i.unit)}`;
    } else {
      label = `${base} 중 장바구니에`;
      headline = `${qty(cart, i.unit)} 담았어요`;
      if (over > 0) hint = `필요한 양보다 ${qty(over, i.unit)} 더 담았어요`;
      else if (more > 0) hint = `${qty(more, i.unit)} 더 담기`;
      else hint = '필요한 만큼 담았어요 · 구매 기록 전';
    }

    const busy = { value: false };
    const setCart = async (value, key) => {
      if (busy.value) return;
      busy.value = true;
      try {
        await api(`${API}/items/${i.id}`, { method: 'PATCH', body: { cart_qty: Math.max(0, Math.round(value * 100) / 100) } });
        await refresh();
        renderItemSheet(i.id, key); // 시트는 열어 둔 채 내용만 새로 그림 (구매 완료는 바뀌지 않음)
      } catch (e) { toast(e.message); busy.value = false; }
    };

    const ring = el('div', { class: 'dv-ring', role: 'img',
      'aria-label': `장바구니 기록 ${qty(cart, i.unit)}, ${need > 0 ? `필요 ${qty(need, i.unit)}` : '구매 완료'}` },
    el('span', {}, need > 0 ? `${fmt(cart)}/${fmt(need)}` : '완료'));
    ring.style.setProperty('--p', `${ratio * 100}%`);
    const bar = el('span', {});
    bar.style.width = `${ratio * 100}%`;

    const area = el('div', { class: 'dv-area' });
    const minus = el('button', { type: 'button', 'data-key': 'minus', 'aria-label': `장바구니 기록 1${i.unit} 줄이기`, disabled: cart <= 0,
      onclick: () => setCart(cart - 1, 'minus') }, '−');
    const plus = el('button', { type: 'button', 'data-key': 'plus', 'aria-label': `장바구니 기록 1${i.unit} 늘리기`,
      onclick: () => setCart(cart + 1, 'plus') }, '+');

    $('item-body').replaceChildren(el('div', { class: 'dv' },
      el('div', { class: 'dv-hero' },
        ring,
        el('div', { class: 'dv-grow' },
          el('div', { class: 'dv-label' }, label),
          el('div', { class: 'dv-strong' }, headline),
          el('div', { class: 'dv-bar', 'aria-hidden': 'true' }, bar),
          el('div', { class: `dv-hint${over > 0 ? ' warn' : ''}` }, hint))),
      el('div', { class: 'dv-status' },
        el('div', { class: 'dv-status-label' }, el('span', { class: 'dv-ico' }, icon('cart')), '장바구니 기록'),
        el('div', { class: 'dv-stepper' }, minus, el('b', { 'aria-live': 'polite' }, qty(cart, i.unit)), plus)),
      el('div', { class: 'dv-summary' },
        '구매 완료 ', el('b', {}, qty(Math.max(i.purchased_qty, 0), i.unit)),
        el('span', { class: 'dv-dot', 'aria-hidden': 'true' }, ' · '),
        '남은 구매 ', el('b', { class: 'dv-orange' }, qty(need, i.unit))),
      el('div', { class: 'dv-actions' },
        el('button', { type: 'button', class: 'dv-primary', disabled: i.done, onclick: () => showPurchaseForm(i, area) }, icon('check'), '구매 완료 기록'),
        el('button', { type: 'button', onclick: () => setHold(i, !i.on_hold) }, icon(i.on_hold ? 'play' : 'pause'), i.on_hold ? '다시 넣기' : '보류'),
        el('button', { type: 'button', 'data-key': 'edit', onclick: () => showEditForm(i, area) }, icon('pencil'), '수정'),
        el('button', { type: 'button', class: 'dv-quiet', onclick: () => openDelete(i) }, icon('trash'), '삭제')),
      area,
      i.url ? el('p', { class: 'dv-link' }, el('a', { href: i.url, target: '_blank', rel: 'noopener noreferrer' }, '상품 링크 열기 (새 창)')) : null,
      el('p', { class: 'dv-note' }, '장바구니 수량은 쇼핑몰이 아니라 에이밀에 직접 기록한 값이에요. 구매 완료는 버튼을 눌러 실제 산 수량을 확인한 뒤 기록해요.'),
      i.legacy_text ? el('p', { class: 'dv-note' }, `이전 데이터 원문: ${i.legacy_text}`) : null));
    if (focusKey) $('item-body').querySelector(`[data-key="${focusKey}"]`)?.focus();
  }

  function showPurchaseForm(i, area) {
    const requestId = uid(); // 폼을 열 때 한 번 만들어 두 번 눌러도 한 번만 기록
    const msg = el('p', { class: 'form-msg span-2', role: 'status' });
    const form = el('form', { class: 'subform form-grid' },
      el('label', {}, `산 수량 (${i.unit})`, el('input', { name: 'quantity', type: 'number', min: '0.01', step: 'any', required: true, value: fmt(i.remaining_to_buy || 1) })),
      el('label', {}, '구매 날짜', el('input', { name: 'date', type: 'date', required: true, value: todayISO(), max: todayISO() })),
      msg,
      el('button', { type: 'submit', class: 'primary span-2' }, '구매 완료로 기록'));
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      msg.className = 'form-msg span-2';
      const fd = new FormData(form);
      const quantity = Number(fd.get('quantity'));
      if (!(quantity > 0)) return fail(msg, '산 수량을 0보다 크게 입력해 주세요.');
      const btn = form.querySelector('button[type=submit]');
      btn.disabled = true;
      try {
        const expense = await api(`${API}/items/${i.id}/purchases`, { method: 'POST', body: {
          request_id: requestId, quantity, amount: null, purchased_on: String(fd.get('date')),
        } });
        closeSheets(true);
        await refresh();
        purchaseDone(expense);
      } catch (err) { fail(msg, err.message); btn.disabled = false; }
    });
    area.replaceChildren(form);
    form.querySelector('input').focus();
  }


  function showEditForm(i, area) {
    const msg = el('p', { class: 'form-msg span-2', role: 'status' });
    const form = el('form', { class: 'subform form-grid' },
      el('label', { class: 'span-2' }, '품목', el('input', { name: 'name', required: true, maxlength: '50', value: i.name })),
      el('label', {}, '계획 수량', el('input', { name: 'planned_qty', type: 'number', min: '0.01', step: 'any', required: true, value: fmt(i.planned_qty) })),
      el('label', {}, '단위', el('input', { name: 'unit', maxlength: '10', required: true, value: i.unit })),
      el('label', { class: 'span-2' }, '상품 링크 (선택, https://)', el('input', { name: 'url', type: 'url', maxlength: '500', value: i.url || '' })),
      el('label', { class: 'span-2' }, '메모 (선택)', el('input', { name: 'memo', maxlength: '100', value: i.memo || '' })),
      msg,
      el('button', { type: 'submit', class: 'primary span-2' }, '저장'));
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      msg.className = 'form-msg span-2';
      const fd = new FormData(form);
      const url = String(fd.get('url')).trim();
      if (url && !/^https?:\/\//i.test(url)) return fail(msg, '링크는 http:// 또는 https://로 시작해야 해요.');
      try {
        await api(`${API}/items/${i.id}`, { method: 'PATCH', body: {
          name: String(fd.get('name')).trim(), planned_qty: Number(fd.get('planned_qty')),
          unit: String(fd.get('unit')).trim(), url: url || null, memo: String(fd.get('memo')).trim() || null,
        } });
        await refresh();
        renderItemSheet(i.id, 'edit');
        toast('저장했어요.');
      } catch (err) { fail(msg, err.message); }
    });
    area.replaceChildren(form);
    form.querySelector('input').focus();
  }

  function openDeleteConfirmation(title, note, confirm, list) {
    $('delete-title').textContent = title;
    $('delete-body').replaceChildren(
      el('p', { id: 'delete-note', class: 'note' }, note),
      ...(list ? [list] : []),
      el('div', { class: 'sheet-actions' },
        el('button', { type: 'button', class: 'secondary', 'data-close': true }, '취소'),
        el('button', { type: 'button', class: 'primary', onclick: confirm }, '삭제')));
    hideToast();
    openSheet('delete-sheet');
  }

  function openDelete(i) {
    if (i.source === 'auto') return openAutoDrop(i);
    deleteFromDetails = activeSheet?.id === 'item-sheet';
    openDeleteConfirmation(`${i.name}을(를) 삭제하시겠습니까?`, '이미 기록한 구매는 남아요. 나중에 살 거라면 보류를 쓰세요.', async (event) => {
      const button = event.currentTarget;
      button.disabled = true;
      try { await deleteItem(i.id); closeSheets(true); await refresh(); toast(`${i.name}을(를) 삭제했어요.`); }
      catch (e) { toast(e.message); button.disabled = false; }
    });
  }

  // ---------- 품목 추가 ----------
  $('open-add').addEventListener('click', () => {
    $('add-msg').textContent = '';
    openSheet('add-sheet');
  });
  $('add-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const form = e.currentTarget;
    const msg = $('add-msg');
    msg.className = 'form-msg span-2';
    const fd = new FormData(form);
    try {
      const res = await api(`${API}/items`, { method: 'POST', body: {
        name: String(fd.get('name')).trim(), planned_qty: Number(fd.get('planned_qty')),
        unit: String(fd.get('unit')).trim() || null,
      } });
      await refresh();
      if (res.created) { form.reset(); closeSheets(true); toast(`'${res.item.name}' 항목을 추가했어요.`); }
      else msg.textContent = `'${res.item.name}' 항목이 이미 살 것에 있어요.`;
    } catch (err) { fail(msg, err.message); }
  });

  // ---------- 구매 기록 ----------
  function shiftMonth(delta) {
    const [y, m] = state.month.split('-').map(Number);
    state.month = monthOf(new Date(y, m - 1 + delta, 1));
    loadHistory();
  }
  $('prev-month').addEventListener('click', () => shiftMonth(-1));
  $('next-month').addEventListener('click', () => shiftMonth(1));

  function dateTitle(iso) {
    const [y, m, d] = iso.split('-').map(Number);
    const date = new Date(y, m - 1, d);
    const today = new Date(); today.setHours(0, 0, 0, 0);
    const diff = Math.round((today - date) / 86400000);
    const md = `${m}월 ${d}일`;
    if (diff === 0) return `오늘 · ${md}`;
    if (diff === 1) return `어제 · ${md}`;
    return `${md} (${'일월화수목금토'[date.getDay()]})`;
  }

  async function loadHistory() {
    const [y, m] = state.month.split('-').map(Number);
    $('month-label').textContent = `${y}년 ${m}월`;
    $('next-month').disabled = state.month >= monthOf(new Date());
    const params = new URLSearchParams({ month: state.month });
    try { state.history = await api(`${API}/purchases?${params}`); }
    catch (e) { $('history-summary').textContent = e.message; return; }
    renderHistory();
  }

  // ---------- 구매 기록 타임라인 ----------
  // 카테고리는 냉장고에 저장된 값만 씁니다(기록에 category가 있을 때). 없으면 임의로 분류하지 않고 '미분류' + 기본 아이콘.
  // 냉장고 모듈(지훈) API가 생기면 기록/품목에 category를 채우는 쪽만 연결하면 아이콘이 자동으로 바뀝니다.
  const CATEGORY_ICONS = {
    두부류: 'M12 3 4 7.5v9L12 21l8-4.5v-9zM4 7.5 12 12l8-4.5M12 12v9',
    육류: 'M15.5 4.5a5.5 5.5 0 0 1 0 11c-1.6 0-2.4.8-3.2 1.9l-1.8 2.6a2.2 2.2 0 1 1-3.4-2.8l.4-.5a2.2 2.2 0 1 1-2.6-3.3l2.7-1.7c1-.7 1.8-1.5 1.8-3A4.5 4.5 0 0 1 15.5 4.5zM15 9.5h.01',
    채소: 'M2.5 21.5s4.5-1.2 9.8-6.5c2.7-2.7 3.2-5.6 1.3-7.5s-4.8-1.4-7.5 1.3C.8 14.1 2.5 21.5 2.5 21.5zM8.5 13l2 2M11 10.5l2 2M15 3s1 2 0 4M21 9s-2-1-4 0M17 4l-2.5 3',
    밀키트: 'M3 11h18M5 11v6a3 3 0 0 0 3 3h8a3 3 0 0 0 3-3v-6M9 7c0-1 .8-1.5.8-2.5M12 7c0-1 .8-1.5.8-2.5M15 7c0-1 .8-1.5.8-2.5M2 11h2M20 11h2',
    유제품: 'M8 2h8M9 2v3l-2 3v12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2V8l-2-3V2M7 12h10',
    달걀: 'M12 3c-3.5 0-6.5 5.4-6.5 10a6.5 6.5 0 0 0 13 0C18.5 8.4 15.5 3 12 3z',
    과일: 'M12 7c-2-2.5-7-2-7 3.5 0 4.6 3.3 10 6 10 .6 0 .7-.3 1-.3s.4.3 1 .3c2.7 0 6-5.4 6-10C19 5 14 4.5 12 7zM12 7c0-2 1-3.5 3-4',
    수산물: 'M2 12s3.5-6 10-6c4.6 0 7.4 3 8.5 4.5L23 8v8l-2.5-2.5C19.4 15 16.6 18 12 18 5.5 18 2 12 2 12zM7.5 11.5h.01',
  };
  const DEFAULT_CATEGORY_ICON = 'M6 8h12l-1 12a2 2 0 0 1-2 2H9a2 2 0 0 1-2-2zM9 8V6a3 3 0 0 1 6 0v2';
  const recordCategory = (r) => (typeof r.category === 'string' && r.category.trim()) || null;
  function categoryIcon(category) {
    const svg = icon('check');
    svg.setAttribute('class', 'tl-svg');
    svg.querySelector('path').setAttribute('d', (category && CATEGORY_ICONS[category]) || DEFAULT_CATEGORY_ICON);
    return svg;
  }
  function timelineDate(iso) {
    const [y, m, d] = iso.split('-').map(Number);
    const date = new Date(y, m - 1, d);
    const today = new Date(); today.setHours(0, 0, 0, 0);
    const diff = Math.round((today - date) / 86400000);
    if (diff === 0) return `오늘 · ${m}월 ${d}일`;
    if (diff === 1) return `어제 · ${m}월 ${d}일`;
    return `${m}월 ${d}일 · ${'일월화수목금토'[date.getDay()]}요일`;
  }
  function timelineDay(title, rows) {
    return el('section', { class: 'tl-day' },
      el('h2', { class: 'tl-date' }, el('span', { class: 'tl-rail' }, el('span', { class: 'tl-dot', 'aria-hidden': 'true' })), title),
      rows);
  }
  function timelineRow({ category, name, sub, onclick, label }) {
    const children = [
      el('span', { class: 'tl-rail' }, el('span', { class: 'tl-icon' }, categoryIcon(category))),
      el('span', { class: 'tl-main' }, el('span', { class: 'tl-name' }, name), el('span', { class: 'tl-sub' }, sub)),
    ];
    if (!onclick) return el('div', { class: 'tl-item' }, children);
    return el('button', { type: 'button', class: 'tl-item', onclick, 'aria-label': label },
      children, el('span', { class: 'chev', 'aria-hidden': 'true' }, '›'));
  }

  function renderHistory() {
    const h = state.history;
    $('history-summary').replaceChildren(`${Number(h.month.slice(5))}월 구매 `, el('b', {}, `${h.count}건`));
    const out = [];
    if (!h.items.length && !h.legacy_done.length) out.push(el('p', { class: 'empty' }, '이 달에 기록한 구매가 없어요.'));
    const byDate = new Map(); // 기록은 최신순으로 옴
    for (const r of h.items) {
      if (!byDate.has(r.spent_on)) byDate.set(r.spent_on, []);
      byDate.get(r.spent_on).push(r);
    }
    for (const [day, records] of byDate) {
      out.push(timelineDay(timelineDate(day), records.map((r) => {
        const category = recordCategory(r);
        const name = `${r.item_name} ${qty(r.quantity || 0, r.unit || '')}`;
        const sub = [category || '미분류', r.site?.trim() || (r.receipt_id ? '마트 이름 확인 필요' : '')].filter(Boolean).join(' · ');
        return timelineRow({ category, name, sub, onclick: () => openRecord(r), label: `${name}, ${sub}, 상세 보기` });
      })));
    }
    if (h.legacy_done.length) {
      out.push(timelineDay('이전 구매 기록 · 날짜 모름', h.legacy_done.map((i) => {
        const category = recordCategory(i);
        return timelineRow({ category, name: `${i.name} ${qty(i.purchased_qty, i.unit)}`,
          sub: category || '미분류' });
      })));
    }
    $('history-groups').replaceChildren(out.length && !out[0].classList.contains('empty') ? el('div', { class: 'tl' }, out) : out[0]);
  }

  // 구매 기록 + 냉장고 재고로 고른 추천 (서버 /recommendations). 외부 쇼핑몰이나 LLM을 호출하지 않습니다.
  async function openRecommendations() {
    $('recommend-list').replaceChildren(el('p', { class: 'recommend-empty' }, '추천을 살펴보고 있어요…'));
    openSheet('recommend-sheet');
    try {
      const result = await api(`${API}/recommendations`);
      const ranked = result.items;
      if (!ranked.length) {
        $('recommend-list').replaceChildren(el('p', { class: 'recommend-empty' }, result.fridge_checked
          ? '지금은 추천할 재료가 없어요. 전에 산 재료가 냉장고에서 떨어지거나 소비기한이 다가오면 여기서 제안할게요.'
          : '아직 추천할 구매 기록이 없어요. 구매 기록이 쌓이면 여기서 제안할게요.'));
        return;
      }
      $('recommend-list').replaceChildren(...ranked.map((item) => {
        const button = el('button', { type: 'button', class: 'recommend-add' }, '＋ 추가');
        button.addEventListener('click', async () => {
          button.disabled = true;
          try {
            const result = await api(`${API}/items`, { method: 'POST', body: {
              name: item.name, planned_qty: item.quantity, unit: item.unit, source: 'manual',
            } });
            await refresh();
            toast(result.created ? `${item.name}을(를) 살 것에 추가했어요.` : `${item.name}은(는) 이미 살 것에 있어요.`);
            closeSheets(true);
            if (state.tab !== 'buy') setTab('buy');
          } catch (error) { toast(error.message); button.disabled = false; }
        });
        return el('div', { class: 'recommend-row' },
          el('span', {}, el('strong', {}, `${item.name} ${qty(item.quantity, item.unit)}`),
            el('small', {}, `${item.reason} · 최근 3개월 ${item.count}회 구매`)), button);
      }));
    } catch (error) {
      $('recommend-list').replaceChildren(el('p', { class: 'recommend-empty' }, `추천을 불러오지 못했어요: ${error.message}`));
    }
  }
  $('open-recommend').addEventListener('click', openRecommendations);

  function openRecord(r) {
    $('record-title').textContent = `${r.item_name} ${qty(r.quantity || 0, r.unit || '')}`;
    $('record-sub').textContent = `${dateTitle(r.spent_on)} · 에이밀에 기록한 구매` + (r.site?.trim() ? ` · 마트: ${r.site.trim()}` : '');
    if (r.receipt_id) {
      // 영수증으로 기록한 구매: 결제 총액에 포함, 취소·정정은 영수증 단위로만 (장보기·가계부가 어긋나지 않게)
      $('record-body').replaceChildren(el('div', {},
        r.raw_name ? el('p', { class: 'note' }, `영수증 원문: ${r.raw_name}`) : null,
        r.memo ? el('p', { class: 'note' }, r.memo) : null,
        el('p', { class: 'note' }, '영수증 결제 총액에 포함된 구매예요. 취소·정정은 영수증 화면에서 할 수 있어요.'),
        el('div', { class: 'actions' }, el('a', { class: 'primary', href: `/api/receipt/page?id=${r.receipt_id}`, style: 'display:inline-flex;align-items:center;justify-content:center;text-decoration:none' }, '영수증에서 보기'))));
      openSheet('record-sheet');
      return;
    }
    const msg = el('p', { class: 'form-msg', role: 'status' });
    let confirmCancel = false;
    const cancelBtn = el('button', { type: 'button', class: 'danger-btn' }, '구매 기록 취소');
    cancelBtn.addEventListener('click', async () => {
      if (!confirmCancel) {
        confirmCancel = true;
        cancelBtn.textContent = '한 번 더 누르면 취소돼요';
        msg.textContent = '취소하면 구매 완료 수량이 살 것으로 돌아가요.';
        return;
      }
      closeSheets(true);
      await undoPurchase(r.id);
    });
    $('record-body').replaceChildren(el('div', {}, msg, el('div', { class: 'actions' }, cancelBtn)));
    openSheet('record-sheet');
  }


  // ---------- 말로 기록 ----------
  const EXAMPLES = ['두부 1모 더 담았어', '대파는 보류해 줘', '보류한 대파 다시 살 것에 넣어 줘', '우유 2팩 샀어', '아직 뭐 사야 해?', '지난주에 뭐 샀어?'];
  $('chat-examples').replaceChildren(...EXAMPLES.map((t) => el('button', { type: 'button', onclick: () => { $('chat-input').value = t; $('chat-input').focus(); } }, t)));
  $('composer-open').addEventListener('click', () => openSheet('chat-sheet'));
  addMsg('bot', '품목과 수량을 함께 말씀해 주세요. 쇼핑몰과 연결되어 있지 않아서, 말씀하신 내용을 에이밀에 기록만 해요. 구매 완료는 확인 버튼을 눌러야 저장돼요.');

  function setPending(delta) {
    state.pending = Math.max(0, state.pending + delta);
    $('pending-badge').hidden = state.pending === 0;
    $('pending-badge').textContent = `확인 대기 ${state.pending}`;
  }
  function addMsg(who, ...content) {
    const node = el('div', { class: `msg ${who}` }, ...content);
    $('chat-log').append(node);
    node.scrollIntoView({ block: 'end' });
    return node;
  }

  function confirmRow(node, confirmation) {
    setPending(1);
    node.append(el('ul', {}, confirmation.summary.map((s) => el('li', {}, s))));
    const yes = el('button', { type: 'button', class: 'primary' }, '기록하기');
    const no = el('button', { type: 'button' }, '취소');
    const row = el('div', { class: 'actions' }, yes, no);
    let settled = false;
    const settle = (text) => { if (!settled) { settled = true; setPending(-1); } row.replaceWith(el('p', {}, text)); };
    yes.addEventListener('click', async () => {
      yes.disabled = true; no.disabled = true;
      try {
        const r = await api(`${API}/chat/confirm`, { method: 'POST', body: { token: confirmation.token } });
        settle(`✓ ${r.message}`);
        if (r.expense_id) {
          const undo = el('button', { type: 'button', class: 'undo' }, '실행 취소');
          undo.addEventListener('click', async () => { undo.disabled = true; await undoPurchase(r.expense_id); undo.textContent = '실행 취소함'; });
          node.append(undo);
        }
      } catch (err) { settle(err.message); }
      await refresh();
    });
    no.addEventListener('click', async () => {
      yes.disabled = true; no.disabled = true;
      try { const r = await api(`${API}/chat/cancel`, { method: 'POST', body: { token: confirmation.token } }); settle(r.message); }
      catch (err) { settle(err.message); }
    });
    node.append(row);
  }

  const chatHistory = []; // 최근 대화. LLM이 이어서 이해할 때만 쓰고 저장하지 않음
  window.addEventListener('aimeal-data-changed',()=>refresh().catch(error=>toast(error.message)));
  function remember(text, res) {
    const asked = res.status === 'needs_clarification';
    chatHistory.push({ role: 'user', text }, { role: 'assistant', text: asked ? res.message.slice(0, 500) : '(처리함)' });
    chatHistory.splice(0, chatHistory.length - 6);
  }
  api(`${API}/status`).then((s) => {
    if (s.assistant === 'llm') addMsg('bot', 'AI가 문장을 이해하도록 말씀하신 내용과 최근 대화를 외부 AI 서비스로 보내요. 카드번호 같은 개인정보는 말하지 마세요.');
  }).catch(() => {});

  async function sendChat(text, itemId, history = [...chatHistory]) {
    if (!text) return;
    if (itemId === undefined) addMsg('user', text);
    try {
      const res = await api(`${API}/chat`, { method: 'POST', body: { text, item_id: itemId ?? null, request_id: uid(), history } });
      remember(text, res);
      const node = addMsg('bot', res.message);
      if (res.confirmation) confirmRow(node, res.confirmation);
      if (res.choices && res.choices.length) {
        node.append(el('div', { class: 'actions' }, res.choices.map((c) => el('button', { type: 'button', onclick: (e) => {
          e.currentTarget.parentElement.querySelectorAll('button').forEach((b) => { b.disabled = true; });
          addMsg('user', `→ ${c.label}`);
          sendChat(text, c.item_id, history);
        } }, c.label))));
      }
      if (res.status === 'done') await refresh();
      if (res.parsed.intent === 'history' && state.tab !== 'history') {
        node.append(el('button', { type: 'button', class: 'undo', onclick: () => { closeSheets(true); setTab('history'); } }, '구매 기록 탭에서 보기'));
      }
    } catch (err) {
      addMsg('bot', err.message);
    }
  }
  $('chat-form').addEventListener('submit', (e) => {
    e.preventDefault();
    const input = $('chat-input');
    const text = input.value.trim();
    input.value = '';
    sendChat(text);
  });

  // 음성은 공통 서버 API에서 텍스트로 바꾸고 사용자가 확인한 뒤 보냅니다.
  // 메인 AI 채팅도 같은 /api/speech/transcribe를 호출할 수 있습니다.
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  let recognizer = null;
  let recorder = null;
  let recordingTimer = null;
  function browserSpeechFallback() {
    openSheet('chat-sheet');
    if (!Recognition) {
      addMsg('bot', '음성 입력을 사용할 수 없어요. 문장을 직접 입력해 주세요.');
      return;
    }
    if (recognizer) { recognizer.stop(); return; }
    recognizer = new Recognition();
    recognizer.lang = 'ko-KR';
    recognizer.interimResults = false;
    const mics = [$('composer-mic'), $('chat-mic')];
    mics.forEach((m) => m.classList.add('listening'));
    recognizer.onresult = (e) => { $('chat-input').value = e.results[0][0].transcript; $('chat-input').focus(); };
    recognizer.onerror = (e) => { if (e.error !== 'aborted') addMsg('bot', '음성을 알아듣지 못했어요. 다시 말하거나 직접 입력해 주세요.'); };
    recognizer.onend = () => { mics.forEach((m) => m.classList.remove('listening')); recognizer = null; };
    recognizer.start();
  }
  async function listen() {
    openSheet('chat-sheet');
    if (recorder && recorder.state === 'recording') { recorder.stop(); return; }
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) { browserSpeechFallback(); return; }
    let stream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); }
    catch { browserSpeechFallback(); return; }
    const type = MediaRecorder.isTypeSupported('audio/webm') ? 'audio/webm' :
      MediaRecorder.isTypeSupported('audio/mp4') ? 'audio/mp4' : '';
    recorder = new MediaRecorder(stream, type ? { mimeType: type } : undefined);
    const chunks = [];
    const mics = [$('composer-mic'), $('chat-mic')];
    mics.forEach((m) => m.classList.add('listening'));
    addMsg('bot', '듣고 있어요. 다시 누르면 녹음을 마쳐요. 8초 뒤에는 자동으로 변환해요.');
    recorder.ondataavailable = (event) => { if (event.data.size) chunks.push(event.data); };
    recorder.onstop = async () => {
      clearTimeout(recordingTimer);
      mics.forEach((m) => m.classList.remove('listening'));
      stream.getTracks().forEach((track) => track.stop());
      const audio = new Blob(chunks, { type: recorder.mimeType || type || 'audio/webm' });
      recorder = null;
      if (!audio.size) return;
      const form = new FormData();
      form.append('file', audio, `speech.${audio.type.includes('mp4') ? 'mp4' : 'webm'}`);
      try {
        const response = await fetch('/api/speech/transcribe', { method: 'POST', body: form });
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || '음성을 변환하지 못했어요.');
        $('chat-input').value = data.text;
        $('chat-input').focus();
      } catch (error) { addMsg('bot', error.message); }
    };
    recorder.start();
    recordingTimer = setTimeout(() => { if (recorder?.state === 'recording') recorder.stop(); }, 8000);
  }
  $('composer-mic').addEventListener('click', listen);
  $('chat-mic').addEventListener('click', listen);

  // ---------- 시작 ----------
  loadUI();
  setTab(state.tab);
  refresh().catch((e) => { $('buy-groups').replaceChildren(el('p', { class: 'empty' }, `불러오지 못했어요: ${e.message}`)); });
})();
// 하단 채팅창을 전체 메뉴 옆 작은 말풍선 버튼으로 접어 두기: 누르면 채팅창이 뜨고 다시 누르면 닫힘 (2026-12-11)
(() => {
  const bar = document.querySelector('.composer');
  if (!bar) return;
  const fab = document.createElement('button');
  fab.type = 'button';
  fab.className = 'chat-fab';
  fab.setAttribute('aria-expanded', 'false');
  fab.setAttribute('aria-label', '채팅창 열기');
  fab.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6.5 4h11A2.5 2.5 0 0 1 20 6.5v7a2.5 2.5 0 0 1-2.5 2.5H11l-4.2 3.4c-.5.4-1.3 0-1.3-.6V16A2.5 2.5 0 0 1 4 13.5v-7A2.5 2.5 0 0 1 6.5 4Z"/><path class="dots" d="M8.5 10h.01M12 10h.01M15.5 10h.01"/></svg><i class="chat-fab-dot" hidden></i>';
  document.body.append(fab);
  bar.classList.add('is-collapsible');
  const set = (open) => {
    bar.classList.toggle('is-open', open);
    fab.setAttribute('aria-expanded', String(open));
    fab.setAttribute('aria-label', open ? '채팅창 닫기' : '채팅창 열기');
    if (open) bar.querySelector('.composer-open')?.focus({ preventScroll: true });
  };
  fab.addEventListener('click', () => set(!bar.classList.contains('is-open')));
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && bar.classList.contains('is-open') && !document.querySelector('.sheet:not([hidden])')) { set(false); fab.focus(); }
  });
  // 전체 메뉴 버튼 바로 왼쪽, 같은 높이에 맞춤 (메뉴 버튼은 공통 스크립트가 나중에 만들어서 위치를 다시 잼)
  const place = () => {
    const menu = document.querySelector('.aimeal-floating-menu #open-menu');
    const r = menu?.getBoundingClientRect();
    if (!r || !r.width) return false;
    const root = document.documentElement;
    fab.style.right = `${Math.round(root.clientWidth - r.left + 10)}px`;
    fab.style.bottom = `${Math.round(root.clientHeight - r.bottom + (r.height - fab.offsetHeight) / 2)}px`;
    return true;
  };
  addEventListener('resize', place);
  let tries = 0;
  const wait = setInterval(() => { if (place() || ++tries > 40) clearInterval(wait); }, 100);
  // 장보기: '확인 대기'가 있으면 말풍선에 점 표시
  const badge = document.getElementById('pending-badge');
  if (badge) {
    const sync = () => { fab.querySelector('.chat-fab-dot').hidden = badge.hidden; };
    new MutationObserver(sync).observe(badge, { attributes: true, attributeFilter: ['hidden'] });
    sync();
  }
})();
