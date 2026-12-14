// 에이밀 영수증 확인 화면. 값은 모두 textContent로 넣습니다.
// 순서: ① 영수증 원문 → ② 장보기 연결(또는 연결 없음) → ③ 구매 수량 → 확정 → 「냉장고에 넣을까요?」 시트
(() => {
  'use strict';

  const API = '/api/receipt';
  const $ = (id) => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  // 홈 화면 안 표시 모드 (메인 사진 촬영·첨부 → 영수증 확인). 홈이 iframe으로 띄우고 높이·알림·이동을 맡음
  const EMBED = params.get('embed') === '1';
  if (EMBED) document.body.classList.add('embed');
  const tellHome = (event, extra = {}) => { if (EMBED && window.parent !== window) window.parent.postMessage({ type: 'aimeal-receipt', event, ...extra }, location.origin); };
  const isSent = (l) => l.fridge_status === 'pending_fridge_module' || l.fridge_status === 'sent_to_fridge';
  let view = null;
  let confirmRequestId = null; // 확정 버튼마다 한 번 만들어 두 번 눌러도 한 번만 처리
  let busy = false;
  // 「냉장고에 넣을까요?」 시트 상태
  let fridgeOpen = false;
  let fridgeSel = null; // 체크한 줄 id (Set)
  const fridgeEditing = new Set(); // [수정]을 연 줄 id
  const fridgeExpiry = new Map(); // 줄 id → 소비기한 'YYYY-MM-DD' (선택, 넣을 때만 보냄)
  const fridgeIngredients = new Map(); // 불확실한 품목만 사용자가 확인한 추천용 재료명
  let fridgeAutoChecked = false; // 처음 열 때 한 번만 자동으로 띄움
  let fridgeError = '';
  let headerExpanded;
  let nonFoodExpanded = true;
  const expandedLines = new Set();
  const expandedLinks = new Set();
  let activeLineId = null;

  // ---------- 공통 ----------
  function el(tag, attrs = {}, ...children) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v === null || v === undefined || v === false) continue;
      if (k === 'class') node.className = v;
      else if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
      else node.setAttribute(k, v === true ? '' : v);
    }
    for (const c of children.flat()) if (c !== null && c !== undefined && c !== false && c !== '') node.append(c instanceof Node ? c : String(c));
    return node;
  }
  async function api(path, options = {}) {
    const init = { method: options.method || 'GET', headers: {} };
    if (options.body !== undefined) { init.headers['Content-Type'] = 'application/json'; init.body = JSON.stringify(options.body); }
    const res = await fetch(path, init);
    if (res.status === 401) {  // 로그인 만료: 로그인 화면으로 갔다가 이 화면으로 돌아옴
      (EMBED ? window.top : window).location.href = '/api/profile/screen?next=' + encodeURIComponent(EMBED ? window.top.location.pathname + window.top.location.hash : location.pathname + location.search);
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
  const uid = () => (crypto.randomUUID ? crypto.randomUUID().replace(/-/g, '') : `${Date.now()}${Math.random().toString(16).slice(2)}`);
  const fmt = (n) => (n === null || n === undefined ? '?' : Number.isInteger(n) ? String(n) : String(Math.round(n * 100) / 100));
  const won = (n) => (n === null || n === undefined ? '확인 필요' : `${n.toLocaleString('ko-KR')}원`);
  const productName = (line) => line.brand_product || line.raw_name || '상품명 확인 필요';
  const recordedAmount = (receipt) => receipt.budget_amount === undefined ? receipt.paid_total : receipt.budget_amount;
  const isNonFood = ({line}) => line.kind === 'non_food';
  const todayISO = () => { const d = new Date(); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 10); };
  let toastTimer;
  function toast(text) { if (EMBED) { tellHome('toast', { text }); return; } $('toast').textContent = text; $('toast').hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(() => { $('toast').hidden = true; }, 4000); }

  const STATUS = { draft: '확인 전', recognition_failed: '인식 안 됨 · 직접 입력', confirmed: '확정됨', cancelled: '구매 기록 취소됨' };
  const SOURCE = { upload: '사진', chat_main: '메인 사진', chat_shopping: '장보기 채팅 사진', manual: '직접 입력', demo: '데모 입력' };
  // ---------- 시작 화면 ----------
  async function showStart() {
    document.body.classList.remove('review-open');
    $('start').hidden = false; $('review').hidden = true;
    $('page-title-text').textContent = '영수증 확인';
    try {
      const list = await api(`${API}/receipts`);
      $('recent').replaceChildren(...(list.length ? list.map((r) => el('button', { type: 'button', class: 'recent-row', onclick: () => go(r.id) },
        el('span', { class: 'main' },
          el('b', {}, `${r.purchased_on || '날짜 확인 필요'} · ${r.paid_total === null ? '결제 총액 확인 필요' : won(r.paid_total)}`),
          el('small', {}, `상품 ${r.line_count}개 · ${SOURCE[r.source]}`)),
        el('span', { class: `pill${r.status === 'confirmed' ? '' : ' grey'}` }, STATUS[r.status]))) : [el('p', { class: 'empty' }, '아직 올린 영수증이 없어요.')]));
    } catch (e) { $('recent').replaceChildren(el('p', { class: 'empty' }, e.message)); }
  }
  api(`${API}/status`).then((s) => { $('llm-note').hidden = s.assistant !== 'llm'; }).catch(() => {});
  function go(id) { location.href = `/api/receipt/page?id=${id}${EMBED ? '&embed=1' : ''}`; }

  $('file').addEventListener('change', async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    const msg = $('start-msg');
    msg.className = 'note';
    if (!/^image\/(jpeg|png|webp)$/.test(file.type)) { msg.textContent = 'JPG·PNG·WEBP 사진만 올릴 수 있어요.'; msg.classList.add('error'); return; }
    if (file.size > 8 * 1024 * 1024) { msg.textContent = '사진은 8MB 이하로 올려 주세요.'; msg.classList.add('error'); return; }
    msg.textContent = '사진을 올리고 인식을 시도하고 있어요…';
    const base64 = await new Promise((resolve, reject) => { const r = new FileReader(); r.onload = () => resolve(String(r.result)); r.onerror = reject; r.readAsDataURL(file); });
    try {
      const v = await api(`${API}/recognize`, { method: 'POST', body: { image_base64: base64, content_type: file.type, filename: file.name, source: 'upload' } });
      go(v.receipt.id);
    } catch (err) { msg.textContent = err.message; msg.classList.add('error'); }
  });
  // 응답이 느려도 여러 번 눌려 같은 영수증이 겹쳐 만들어지지 않게 버튼을 잠금
  async function startWith(body) {
    const buttons = [$('start-manual'), $('start-demo')], msg = $('start-msg');
    if (buttons[0].disabled) return;
    buttons.forEach((b) => { b.disabled = true; });
    msg.classList.remove('error'); msg.textContent = '영수증을 만드는 중이에요';
    try { const v = await api(`${API}/receipts`, { method: 'POST', body }); go(v.receipt.id); }
    catch (e) { msg.textContent = e.message; msg.classList.add('error'); buttons.forEach((b) => { b.disabled = false; }); }
  }
  // 확인 화면에서 뒤로 왔을 때 잠긴 채로 남지 않게
  window.addEventListener('pageshow', (e) => { if (e.persisted) location.reload(); });
  $('start-manual').addEventListener('click', () => startWith({ source: 'manual', purchased_on: null, lines: [{}] }));
  // 데모: 화면 확인용 예시 (인식 결과 아님 — 화면에 '데모 입력'으로 표시)
  $('start-demo').addEventListener('click', () => {
    startWith({ source: 'demo', purchased_on: todayISO(), paid_total: 9800, lines: [
      { raw_name: '푸르밀 건강한 두부 300g', quantity: 1, unit: '모', line_amount: 2500 },
      { raw_name: '자연을 담은 저당 요거트 4입', quantity: 1, unit: '개', line_amount: 4300 },
      { raw_name: '국산 대파 1kg', quantity: 1, unit: 'kg', line_amount: 2000 },
      { raw_name: '서울우유 1L', quantity: 1, unit: '팩', line_amount: null },
      { raw_name: '카드 할인', kind: 'discount', line_amount: -500 },
    ] });
  });

  // ---------- 확인 화면 ----------
  async function act(fn, okText) {
    if (busy) return;
    busy = true;
    const keep = document.activeElement && document.activeElement.dataset.key;
    try { view = await fn(); render(); if (okText) toast(okText); }
    catch (e) { toast(e.message); }
    finally {
      busy = false;
      if (keep) document.querySelector(`[data-key="${CSS.escape(keep)}"]`)?.focus();
    }
  }
  const patchHeader = (body) => act(() => api(`${API}/receipts/${view.receipt.id}`, { method: 'PATCH', body }));
  const patchLine = (lineId, body, okText) => act(() => api(`${API}/receipts/${view.receipt.id}/lines/${lineId}`, { method: 'PATCH', body }), okText);

  const editable = () => ['draft', 'recognition_failed'].includes(view.receipt.status);

  // 입력칸: 바뀔 때(blur/enter) 저장. 빈 값은 null(확인 필요)
  function field(label, key, value, { type = 'text', onsave, cls = '', missing = false, step, list, min, placeholder } = {}) {
    const input = el('input', { type, value: value ?? '', 'data-key': key, disabled: !editable(), class: missing ? 'missing' : null, step, min, list, placeholder,
      'aria-invalid': missing ? 'true' : null });
    input.addEventListener('change', () => {
      const raw = input.value.trim();
      let v = raw === '' ? null : raw;
      if (v !== null && type === 'number') v = Number(raw);
      onsave(v);
    });
    return el('label', { class: `f ${cls}` }, `${label}${missing ? ' · 확인 필요' : ''}`, input);
  }

  function render() {
    const r = view.receipt;
    document.body.classList.add('review-open');
    $('start').hidden = true; $('review').hidden = false;
    $('page-title-text').textContent = r.status === 'confirmed' ? '영수증 · 확정됨' : '영수증 상품 연결';
    if (editable() && !confirmRequestId) confirmRequestId = uid();

    // 배너
    const banners = [];
    if (r.source === 'demo') banners.push(el('p', { class: 'banner warn' }, el('b', {}, '데모 입력 '), '화면 확인용 예시예요. 실제 영수증 인식 결과가 아니에요.'));
    if (r.status === 'recognition_failed') banners.push(el('p', { class: 'banner warn' }, el('b', {}, '자동 인식 안 됨 '), r.recognition_error || '사진을 읽지 못했어요. 아래에서 직접 입력해 주세요.'));
    if (view.duplicate_of && r.status !== 'confirmed') banners.push(el('p', { class: 'banner warn' }, el('b', {}, '이미 확정한 영수증과 같아요 '), el('a', { href: `?id=${view.duplicate_of}` }, `#${view.duplicate_of} 보기`), ' · 확정하면 중복으로 기록될 수 있어요.'));
    if (r.status === 'confirmed') banners.push(el('p', { class: 'banner ok' }, el('b', {}, '확정됨 '), `구매 기록과 가계부에 반영했어요. 가계부 기록 ${won(recordedAmount(r))} (1건)`));
    if (r.status === 'cancelled') banners.push(el('p', { class: 'banner' }, el('b', {}, '구매 기록 취소됨 '), '구매 기록과 가계부 결제가 모두 취소됐어요.', r.corrected_to ? [' · ', el('a', { href: `?id=${r.corrected_to}` }, `정정본 #${r.corrected_to}`)] : ''));
    if (r.corrected_from) banners.push(el('p', { class: 'banner' }, `#${r.corrected_from}을(를) 정정한 영수증이에요.`));
    $('banners').replaceChildren(...banners);

    const nonFood = view.lines.filter(isNonFood);
    headerExpanded ??= editable() && nonFood.length > 0;
    renderHeader(r, nonFood);
    const cards = view.lines.filter((lv) => !isNonFood(lv)).map((lv, i) => {
      const card = lineCard(lv, i);
      card.dataset.line = lv.line.id;
      return card;
    });
    if (nonFood.length) cards.push(nonFoodGroup(r, nonFood));
    if (editable()) cards.push(el('button', { type: 'button', class: 'secondary add-line', onclick: () => act(() => api(`${API}/receipts/${r.id}/lines`, { method: 'POST', body: {} })) }, '+ 상품 줄 추가'));
    $('lines').replaceChildren(...cards); // replaceChildren은 null을 글자로 넣으므로 배열로만
    renderFooter(r);
    if (!fridgeAutoChecked) {
      fridgeAutoChecked = true;
      // 확정했는데 아직 고르지 않은 영수증이면 바로 띄움 ('나중에 결정하기'를 누른 영수증은 버튼으로만 열기)
      if (r.status === 'confirmed' && !r.fridge_decision && view.lines.some((lv) => lv.line.kind === 'product' && lv.line.fridge_status === 'not_selected')) openFridge();
    }
    renderFridge();
  }

  // ③ 날짜·결제 총액 (영수증 전체)
  function renderHeader(r, nonFood) {
    const missing = new Set(r.needs_check);
    if (!headerExpanded) {
      $('header-card').replaceChildren(el('div', { class: 'card head-card compact-head' },
        el('div', { class: 'compact-head-main' },
          el('div', {}, el('span', { class: 'compact-kicker' }, '마트 이름'),
            el('strong', {}, r.store_raw?.trim() || r.store_label?.trim() || '마트 이름 확인 필요')),
          el('div', {}, el('span', { class: 'compact-kicker' }, '구매 날짜'),
            el('strong', {}, r.purchased_on || '날짜 확인 필요')),
          el('div', {}, el('span', { class: 'compact-kicker' }, editable() ? '가계부 반영 예정' : '가계부 반영'),
            el('strong', {}, won(recordedAmount(r))))),
        el('button', { type: 'button', class: 'secondary small', onclick: () => { headerExpanded = true; renderHeader(r, nonFood); } }, '영수증 정보 수정')));
      return;
    }
    const head = el('div', { class: 'card head-card' },
      el('div', { class: 'step-head' }, '영수증 정보 · 마트 이름 · 구매 날짜 · 결제 총액', el('span', { class: 'spacer' }),
        el('button', { type: 'button', class: 'ghost small', onclick: () => { headerExpanded = false; renderHeader(r, nonFood); } }, '접기')),
      el('div', { class: 'head-top' },
        r.has_image ? el('a', { href: `${API}/receipts/${r.id}/image`, target: '_blank', rel: 'noopener noreferrer', 'aria-label': '원본 사진 보기' },
          el('img', { class: 'thumb', src: `${API}/receipts/${r.id}/image`, alt: '영수증 사진' })) : null,
        el('div', { class: 'head-grid' },
          field('마트 이름', 'store_raw', r.store_raw || r.store_label, { placeholder: '영수증에 적힌 마트 이름', onsave: (v) => patchHeader({ store_raw: v }) }),
          field('구매 날짜', 'purchased_on', r.purchased_on, { type: 'date', missing: missing.has('구매 날짜'), onsave: (v) => patchHeader({ purchased_on: v }) }),
          field('실제 결제 총액 (원)', 'paid_total', r.paid_total, { type: 'number', min: '0', step: '1', missing: missing.has('결제 총액'), onsave: (v) => patchHeader({ paid_total: v }) }))),
      nonFood.length ? budgetOptions(r, nonFood.length) : null,
      el('div', { class: 'totals' },
        el('span', {}, '결제 총액 ', el('b', {}, won(r.paid_total))),
        el('span', {}, '가계부 반영 ', el('b', {}, won(recordedAmount(r))), ' (1건)')),
      r.total_difference ? el('p', { class: 'note' }, `줄 합계와 결제 총액이 ${won(Math.abs(r.total_difference))} 달라요. 할인·배송비·반품을 확인해 주세요.`) : null);
    $('header-card').replaceChildren(head);
  }

  function budgetOptions(r, count) {
    const excludes = r.budget_excludes_non_food !== false;
    const withoutNonFood = r.non_food_total == null || r.paid_total == null
      ? null : Math.max(r.paid_total - r.non_food_total, 0);
    const option = (exclude, label, amount) => el('button', {
      type: 'button', 'aria-pressed': String(exclude === excludes), disabled: !editable(), 'data-key': `budget-${exclude ? 'exclude' : 'include'}`,
      onclick: () => { if (exclude !== excludes) patchHeader({budget_excludes_non_food: exclude}); },
    }, el('span', {}, label), el('strong', {}, won(amount)));
    return el('div', { class: 'budget-options' },
      el('p', { class: 'budget-options-label', id: 'budget-options-label' }, `가계부에 기록할 금액 · 비식재료 ${count}개`),
      el('div', { class: 'budget-choice', role: 'group', 'aria-labelledby': 'budget-options-label' },
        option(true, '비식재료 빼고 (기본)', withoutNonFood),
        option(false, '비식재료 포함', r.paid_total)),
      r.non_food_total_estimated
        ? el('p', { class: 'note' }, `비식재료 금액 ${won(r.non_food_total)}은 결제 총액에서 나머지 상품·할인·배송비 금액을 빼서 계산했어요.`) : null);
  }

  function nonFoodGroup(r, lines) {
    const missing = lines.filter(({line}) => line.line_amount == null);
    const estimated = r.non_food_total_estimated && missing.length === 1
      ? r.non_food_total - lines.reduce((sum, {line}) => sum + (line.line_amount ?? 0), 0) : null;
    const group = el('details', { class: 'non-food-group', open: nonFoodExpanded },
      el('summary', {}, el('strong', {}, `먹는 것이 아니라 제외한 상품 ${lines.length}개`),
        el('span', {class: 'non-food-chevron', 'aria-hidden': 'true'},
          el('span', {class: 'non-food-collapse'}, '접기 ▴'), el('span', {class: 'non-food-expand'}, '펼치기 ▾'))),
      lines.map(({line}) => {
        const inferred = line.line_amount == null && estimated != null;
        return el('div', { class: 'non-food-row' },
          el('div', {},
            el('span', {}, productName(line), ' · ', won(line.line_amount ?? estimated)),
            inferred ? el('p', { class: 'note' }, '금액은 결제 총액에서 계산했어요.') : null,
            editable() && line.line_amount == null && !inferred
              ? field('금액 (원)', `non-food-amt-${line.id}`, null, {type: 'number', step: '1', min: '0', onsave: (v) => patchLine(line.id, {line_amount: v})}) : null),
          editable() ? el('button', { type: 'button', class: 'secondary small',
            'aria-label': `${productName(line)} 식재료로 되돌리기`, onclick: () => patchLine(line.id, {kind: 'product'}) }, '식재료로 되돌리기') : null);
      }));
    group.addEventListener('toggle', () => { if (group.isConnected) nonFoodExpanded = group.open; });
    return group;
  }

  function lineCard(lv, index) {
    const l = lv.line;
    const r = view.receipt;
    const ed = editable();
    const missing = new Set(l.needs_check);
    const saveLine = (body) => patchLine(l.id, body);
    const product = l.kind === 'product';
    const name = product ? productName(l) : l.raw_name || '항목명 확인 필요';
    const originalName = product && l.raw_name !== name && l.raw_name ? el('p', {class: 'source-name'}, `영수증 원문: ${l.raw_name}`) : null;
    const nameNote = product && lv.name_note ? el('p', {class: 'name-note'}, '✦ ', lv.name_note) : null;
    const detailsOpen = expandedLines.has(l.id) || (ed && (!l.raw_name || (product && (!l.quantity || !l.unit))));
    if (product && l.id !== activeLineId && ed) {
      const linkText = l.link_mode === 'item' ? `장보기 ‘${lv.linked_item_name || `항목 #${l.shopping_item_id}`}’에 연결`
        : '장보기 연결 없음';
      return el('article', { class: 'card line-card', 'aria-label': `${index + 1}번 상품 ${name}` },
        el('div', {class: 'collapsed-line'},
          el('div', { class: 'collapsed-copy' }, el('strong', {}, name), originalName,
            el('span', {}, [`${fmt(l.quantity)}${l.unit || ''}`, won(l.line_amount), storageLabel(l.fridge_storage), linkText].filter(Boolean).join(' · '))),
          el('button', { type: 'button', class: 'secondary small', onclick: () => { activeLineId = l.id; render(); } }, '내용 보기')),
        nameNote);
    }

    // ① 영수증 원문
    const kindSel = el('select', { 'data-key': `kind-${l.id}`, disabled: !ed, 'aria-label': '줄 종류' },
      el('option', { value: 'product', selected: l.kind === 'product' }, '상품'), el('option', { value: 'discount', selected: l.kind === 'discount' }, '할인'), el('option', { value: 'fee', selected: l.kind === 'fee' }, '배송비·기타'));
    kindSel.addEventListener('change', () => saveLine({ kind: kindSel.value }));
    const step1 = el('div', { class: 'step' },
      el('div', { class: 'step-head' }, '영수증 상품', el('span', { class: 'spacer' }),
        ed && product ? el('button', { type: 'button', class: 'ghost small', onclick: () => { activeLineId = null; render(); } }, '접기') : null),
      el('p', { class: 'raw' }, name), originalName,
      el('p', { class: 'raw-meta' }, product ? `${fmt(l.quantity)}${l.unit || ''} · ${won(l.line_amount)}` : won(l.line_amount)),
      nameNote,
      ed ? el('button', { type: 'button', class: 'detail-toggle', 'aria-expanded': String(detailsOpen),
        onclick: () => { if (expandedLines.has(l.id)) expandedLines.delete(l.id); else expandedLines.add(l.id); render(); } },
        detailsOpen ? '상품 정보 접기' : '상품명·수량·금액 수정') : null,
      ed && detailsOpen ? el('div', { class: 'grid-4 detail-fields' },
        field('상품명 (영수증 그대로)', `raw-${l.id}`, l.raw_name, { cls: 'name', missing: missing.has('상품명'), onsave: (v) => saveLine({ raw_name: v }) }),
        product ? field('수량', `qty-${l.id}`, l.quantity, { type: 'number', step: 'any', min: '0', missing: missing.has('수량'), onsave: (v) => saveLine({ quantity: v }) }) : el('label', { class: 'f' }, '종류', kindSel),
        product ? field('단위', `unit-${l.id}`, l.unit, { missing: missing.has('단위'), onsave: (v) => saveLine({ unit: v }) }) : el('span', {}),
        field('금액 (원)', `amt-${l.id}`, l.line_amount, { type: 'number', step: '1', missing: missing.has('금액'), onsave: (v) => saveLine({ line_amount: v }) })) : null,
      ed && product ? storagePicker(l, (v) => saveLine({ fridge_storage: v }), 'rs') : null,
      ed && detailsOpen && product ? el('div', { class: 'grid-2 ingredient-extra' },
        field('브랜드·상품명', `brand-${l.id}`, l.brand_product, { onsave: (v) => saveLine({ brand_product: v }) }),
        field('용량', `size-${l.id}`, l.size_text, { onsave: (v) => saveLine({ size_text: v }) })) : null,
      ed && product ? el('div', { class: 'line-actions' },
        detailsOpen ? el('label', { class: 'f', style: 'flex-direction:row;align-items:center;gap:6px;white-space:nowrap' }, '종류', kindSel) : null,
        detailsOpen ? el('button', { type: 'button', class: 'ghost small',
          onclick: () => act(() => api(`${API}/receipts/${r.id}/lines/${l.id}`, { method: 'DELETE' })) }, '이 상품 제외') : null,
        el('button', { type: 'button', class: 'secondary small', onclick: () => {
          if (!view.lines.some(isNonFood)) headerExpanded = true;
          saveLine({kind: 'non_food', link_mode: 'none'});
        } }, '식재료 아님')) : null);

    if (!product) {
      return el('article', { class: 'card line-card non-product', 'aria-label': `${index + 1}번 줄 (${l.kind === 'discount' ? '할인' : '기타'})` }, step1,
        ed ? el('div', { class: 'line-actions' }, el('button', { type: 'button', class: 'ghost small', onclick: () => act(() => api(`${API}/receipts/${r.id}/lines/${l.id}`, { method: 'DELETE' })) }, '줄 삭제')) : null,
        el('p', { class: 'fine' }, '할인·배송비 줄은 구매 기록을 만들지 않고 합계 비교에만 써요.'));
    }

    // ② 장보기 연결
    const candidates = lv.link_candidates;
    const linkedId = l.link_mode === 'item' ? l.shopping_item_id : null;
    const candButtons = candidates.map((c) => el('button', { type: 'button', class: 'cand', 'aria-pressed': String(linkedId === c.item_id), disabled: !ed,
      onclick: () => saveLine({ link_mode: 'item', shopping_item_id: c.item_id, ...(!l.standard_name ? { standard_name: c.name } : {}) }) },
      el('span', { class: 'dot', 'aria-hidden': 'true' }),
      el('span', { class: 'main' }, el('b', {}, c.name),
        el('small', {}, `살 것 ${fmt(c.remaining)}${c.unit}${c.on_hold ? ' · 보류 중' : ''} · ${c.reason}`,
          c.unit_matches ? '' : linkedId === c.item_id && l.link_qty
            ? ` · ${fmt(l.quantity)}${l.unit || ''} → ${fmt(l.link_qty)}${c.unit} 자동 반영`
            : el('span', { class: 'warn' }, ` · 단위 다름(${l.unit || '?'} ↔ ${c.unit})`)))));
    if (linkedId && !candidates.some((c) => c.item_id === linkedId)) {
      candButtons.unshift(el('button', { type: 'button', class: 'cand', 'aria-pressed': 'true', disabled: true },
        el('span', { class: 'dot' }), el('span', { class: 'main' }, el('b', {}, `장보기 항목 #${linkedId}`), el('small', {}, '선택한 항목'))));
    }
    candButtons.push(el('button', { type: 'button', class: 'cand', 'aria-pressed': String(l.link_mode === 'none'), disabled: !ed,
      onclick: () => saveLine({ link_mode: 'none' }) },
      el('span', { class: 'dot' }), el('span', { class: 'main' }, el('b', {}, '연결 없음 · 계획 없이 구매'), el('small', {}, '구매 기록에만 남기고 살 것 목록에는 추가하지 않아요'))));
    const linkedCand = candidates.find((c) => c.item_id === linkedId);
    const needLinkQty = linkedCand && !linkedCand.unit_matches;
    const applyQty = l.link_qty || l.quantity;
    if (!ed) {
      // 확정·취소 후: 고르는 화면 대신 결과만
      const linkedName = lv.linked_item_name ? `${lv.linked_item_name}` : `장보기 항목 #${l.shopping_item_id}`;
      const done = r.status === 'confirmed' ? '기록됨' : '기록했다가 취소됨';
      const step2Done = el('div', { class: 'step' },
        el('div', { class: 'step-head' }, el('span', { class: 'step-no' }, '2'), '장보기 연결', el('span', { class: 'spacer' }), el('span', { class: 'step-no' }, '3')),
        l.link_mode === 'item'
          ? el('p', { class: 'result' }, '장보기 ', el('b', {}, linkedName), `에 연결 · ${fmt(l.link_qty || l.quantity)}${lv.linked_item_unit || l.unit || ''} 구매 완료로 ${done}`)
          : el('p', { class: 'result' }, el('b', {}, '연결 없음 · 계획 없이 구매'), `로 ${done} · ${name} ${fmt(l.quantity)}${l.unit || ''}`),
        r.status === 'confirmed' && l.link_mode === 'item' ? el('div', { class: 'line-actions' }, twoStep('장보기 연결 해제', '해제하면 그 항목의 구매 완료 수량만 되돌리고, 이 구매는 「계획 없이 구매」로 남아요. 가계부 결제액은 그대로예요.',
          () => act(() => api(`${API}/receipts/${r.id}/lines/${l.id}/unlink`, { method: 'POST' }), '장보기 연결을 해제했어요.'))) : null);
      return el('article', { class: 'card line-card', 'aria-label': `${index + 1}번 상품 ${l.raw_name || ''}` }, step1, step2Done, fridgeSummary(lv, r));
    }
    const linksOpen = expandedLinks.has(l.id);
    const step2 = el('div', { class: 'step link-step' },
      el('div', { class: 'link-summary' },
        el('div', {}, el('span', { class: 'link-caption' }, '장보기'),
          el('strong', {}, linkedCand ? `${linkedCand.name} 연결됨` : '연결 없음 · 계획 없이 구매')),
        el('button', { type: 'button', class: 'detail-toggle', 'aria-expanded': String(linksOpen),
          onclick: () => { if (linksOpen) expandedLinks.delete(l.id); else expandedLinks.add(l.id); render(); } }, linksOpen ? '접기' : '변경')),
      linksOpen ? el('div', { class: 'cands', role: 'group', 'aria-label': '연결할 장보기 항목' }, candButtons) : null,
      l.link_mode === 'unset' ? el('p', { class: 'note' }, '자동으로 연결할 장보기 항목이 없어요. 선택하지 않고 넘어가도 돼요.') : null,
      needLinkQty && ed ? el('div', { class: 'grid-2', style: 'margin-top:8px' },
        field(`장보기에 반영할 수량 (${linkedCand.unit})`, `lq-${l.id}`, l.link_qty, { type: 'number', step: 'any', min: '0', missing: !l.link_qty, onsave: (v) => saveLine({ link_qty: v }) })) : null,
      // ③ 이 줄의 구매 수량 결과
      needLinkQty && !l.link_qty ? el('p', { class: 'result' }, `단위가 달라요. 위에 ${linkedCand.unit} 단위 수량을 입력해 주세요.`) :
      linkedCand ? el('p', { class: 'result' }, '저장 시 ', el('b', {}, `${linkedCand.name} ${fmt(applyQty)}${linkedCand.unit}`),
        ` 구매 완료 → 살 것 ${fmt(linkedCand.remaining)}${linkedCand.unit} 중 ${fmt(Math.max(linkedCand.remaining - (applyQty || 0), 0))}${linkedCand.unit} 남음`) : null,
      l.link_mode === 'none' ? el('p', { class: 'result' }, '저장 시 ', el('b', {}, `${name} ${fmt(l.quantity)}${l.unit || ''}`), ' 계획 없이 구매로 기록') : null);

    return el('article', { class: 'card line-card', 'aria-label': `${index + 1}번 상품 ${name}` }, step1, step2);
  }

  // 확정 후 줄 카드에는 냉장고 결과만 한 줄로
  function fridgeSummary(lv, r) {
    const l = lv.line;
    if (r.status !== 'confirmed' && l.fridge_status !== 'cancelled') return null;
    const text = {
      pending_fridge_module: `연결 대기 · ${l.fridge_name || ''} ${fmt(l.fridge_qty)}${l.fridge_unit || ''}`,
      sent_to_fridge: `넣음 · ${l.fridge_name || ''} ${fmt(l.fridge_qty)}${l.fridge_unit || ''}`,
      excluded: '넣지 않음 (구매 기록은 그대로)',
      cancelled: '영수증 취소로 넘기기도 취소됨',
      not_selected: '아직 고르지 않음',
    }[l.fridge_status];
    return el('div', { class: 'step' }, el('p', { class: 'result', style: 'margin:0' }, el('b', {}, '냉장고 '), text));
  }

  // ---------- 「냉장고에 넣을까요?」 (확정 후, 구매 기록과 별도) ----------
  const fridgeProducts = () => view.lines.filter((lv) => lv.line.kind === 'product');
  function openFridge() {
    fridgeOpen = true; fridgeSel = null; fridgeError = '';
    fridgeIngredients.clear();
    renderFridge();
    $('fr-title').focus({ preventScroll: EMBED });
    tellHome('top');
  }
  function closeFridge() {
    fridgeOpen = false; fridgeEditing.clear(); fridgeError = '';
    renderFridge();
    tellHome('top');
  }
  // 보관 방법: 냉장고 화면과 같은 이름·순서 (값은 냉장·냉동·실온 그대로)
  const STORAGE_ORDER = ['냉동', '냉장', '실온'];
  const storageLabel = (v) => (v ? `${v}보관` : '');
  function storagePicker(l, onPick, idPrefix) {
    return el('div', { class: `storage-pick${l.fridge_storage ? '' : ' missing'}`, role: 'group', 'aria-label': '보관 방법' },
      el('span', { class: 'storage-pick-label' }, '보관 방법'),
      ...STORAGE_ORDER.map((v) => el('button', { type: 'button', 'aria-pressed': String(l.fridge_storage === v), 'data-key': `${idPrefix}-${v}-${l.id}`,
        onclick: () => { if (l.fridge_storage !== v) onPick(v); } }, storageLabel(v))));
  }

  // 받침에 따라 와/과
  const waGwa = (word) => { const c = (word || '').trim().slice(-1).charCodeAt(0) - 0xac00; return c >= 0 && c <= 11171 && c % 28 ? '과' : '와'; };
  const fridgeMissing = (l) => ['fridge_name', 'fridge_qty', 'fridge_unit', 'fridge_storage'].filter((k) => !l[k]); // 카테고리는 묻지 않음

  function renderFridge() {
    const sheet = $('fridge-sheet');
    const show = fridgeOpen && view && view.receipt.status === 'confirmed';
    sheet.hidden = !show;
    document.body.classList.toggle('sheet-open', show);
    if (!show) return;
    const r = view.receipt;
    const products = fridgeProducts();
    if (!fridgeSel) fridgeSel = new Set(products.filter((lv) => lv.line.fridge_status === 'not_selected').map((lv) => lv.line.id));
    $('fr-sub').textContent = `영수증에서 찾은 식재료 ${products.length}개 · 이름과 수량을 확인해 주세요`;

    const card = (lv) => {
      const l = lv.line;
      const name = l.fridge_name || productName(l);
      const sent = isSent(l);
      const on = sent || fridgeSel.has(l.id);
      const miss = fridgeMissing(l);
      const editing = fridgeEditing.has(l.id) && !sent;
      const meta = el('p', { class: 'fr-meta' },
        l.fridge_qty && l.fridge_unit ? `${fmt(l.fridge_qty)}${l.fridge_unit}` : el('span', { class: 'fr-miss' }, '수량 확인 필요'), ' · ',
        l.fridge_storage ? storageLabel(l.fridge_storage) : el('span', { class: 'fr-miss' }, '보관 방법 선택'),
        fridgeExpiry.get(l.id) ? ` · 소비기한 ${fridgeExpiry.get(l.id).slice(5).replace('-', '/')}` : '');
      const editBtn = sent ? null : el('button', { type: 'button', class: 'fr-edit', 'aria-expanded': String(editing), 'data-key': `fr-edit-${l.id}`,
        onclick: () => {
          if (editing) fridgeEditing.delete(l.id);
          else fridgeEditing.add(l.id);
          renderFridge();
          $('fr-list').querySelector(`[data-key="fr-edit-${l.id}"]`)?.focus({preventScroll: true});
        } }, editing ? '완료' : '수정');
      const linkText = l.link_mode === 'item'
        ? (() => { const t = `${lv.linked_item_name || '장보기 항목'} ${fmt(l.link_qty || l.quantity)}${lv.linked_item_unit || l.unit || ''}`; return `장보기 ‘${t}’${waGwa(t)} 연결됨`; })()
        : '장보기 연결 없음 · 계획 없이 구매';
      const check = el('input', { type: 'checkbox', checked: on, disabled: sent, 'data-key': `fr-chk-${l.id}`,
        'aria-label': `${name} 냉장고에 넣기` });
      check.addEventListener('change', () => {
        if (check.checked) fridgeSel.add(l.id);
        else fridgeSel.delete(l.id);
        fridgeError = '';
        renderFridge();
        $('fr-list').querySelector(`[data-key="fr-chk-${l.id}"]`)?.focus({preventScroll: true});
      });
      return el('article', { class: `fr-item${on ? '' : ' off'}`, 'aria-label': name },
        el('div', { class: 'fr-row' },
          el('label', { class: 'fr-check' }, check),
          el('div', { class: `fr-card${on && miss.length ? ' need' : ''}` },
            el('p', { class: 'fr-name' }, name),
            l.fridge_name ? null : el('span', { class: 'fr-miss' }, '표시 이름 확인 필요'),
            meta),
          editBtn),
        on && !sent && lv.fridge_ingredient_needs_check ? ingredientConfirmation(lv) : null,
        editing ? el('div', {class: 'fr-edit-panel'},
          fridgeEditor(l), storagePicker(l, (v) => patchLine(l.id, { fridge_storage: v }), 'frp'),
          el('p', { class: 'fr-link' }, linkText)) : null,
        sent ? el('div', { class: 'fr-sent' }, el('span', {}, l.fridge_status === 'sent_to_fridge' ? '냉장고에 넣음' : '냉장고로 넘김 · 냉장고 연결 대기'),
          el('button', { type: 'button', class: 'fr-text-btn', onclick: () => act(() => api(`${API}/receipts/${r.id}/lines/${l.id}/exclude-fridge`, { method: 'POST' }), '냉장고 등록에서 뺐어요. 구매 기록은 그대로예요.') }, '빼기')) : null);
    };
    // 보관 방법순으로 나열합니다.
    $('fr-list').replaceChildren(...[...STORAGE_ORDER, null].flatMap((storage) =>
      products.filter((lv) => (lv.line.fridge_storage || null) === storage).map(card)));

    const pick = products.filter((lv) => !isSent(lv.line) && fridgeSel.has(lv.line.id));
    const go = $('fr-go');
    const anySent = products.some((lv) => isSent(lv.line));
    go.textContent = pick.length ? `선택한 ${pick.length}개 냉장고에 넣기` : anySent ? '변경 없이 닫기' : '냉장고에 넣지 않기';
    $('fr-error').textContent = fridgeError;
    $('fr-error').hidden = !fridgeError;
  }

  function fridgeEditor(l) {
    const save = (body) => patchLine(l.id, body);
    const input = (label, key, value, attrs, toBody) => {
      const i = el('input', { value: value ?? '', 'data-key': `${key}-${l.id}`, 'aria-label': label, class: value ? null : 'missing', ...attrs });
      i.addEventListener('change', () => { const v = i.value.trim(); save(toBody(v === '' ? null : v)); });
      return el('label', { class: 'f' }, label, i);
    };
    return el('div', { class: 'fr-editor' },
      input('표시 이름', 'frn', l.fridge_name, { maxlength: '30' }, (v) => ({ fridge_name: v })),
      input('수량', 'frq', l.fridge_qty, { type: 'number', step: 'any', min: '0', inputmode: 'decimal' }, (v) => ({ fridge_qty: v === null ? null : Number(v) })),
      input('단위', 'fru', l.fridge_unit, { maxlength: '10' }, (v) => ({ fridge_unit: v })),
      expiryInput(l));
  }

  function ingredientConfirmation(lv) {
    const l = lv.line;
    const i = el('input', {
      value: fridgeIngredients.get(l.id) ?? '', maxlength: '100',
      'data-key': `fri-${l.id}`, 'aria-label': '추천용 재료 확인',
      placeholder: '예: 콩나물, 우유',
    });
    i.addEventListener('input', () => { fridgeIngredients.set(l.id, i.value.trim()); });
    return el('div', { class: 'fr-editor' },
      el('label', { class: 'f' }, '추천용 재료 확인', i),
      el('p', { class: 'fr-link fr-ingredient-note' }, '상품에 해당하는 재료명을 입력해 주세요. 냉장고에는 상품명이 표시돼요. 해당하는 재료가 없으면 냉장고에 넣기를 해제해 주세요.'));
  }

  // 소비기한 (선택): 비워 두면 냉장고에 '소비기한 미등록'으로 들어감. 영수증 기록에는 저장하지 않음
  function expiryInput(l) {
    const i = el('input', { type: 'date', value: fridgeExpiry.get(l.id) || '', 'data-key': `fre-${l.id}`, 'aria-label': '소비기한 (선택)' });
    i.addEventListener('change', () => { if (i.value) fridgeExpiry.set(l.id, i.value); else fridgeExpiry.delete(l.id); renderFridge(); });
    return el('label', { class: 'f' }, '소비기한 (선택)', i);
  }

  $('fr-go').addEventListener('click', () => {
    const r = view.receipt;
    const products = fridgeProducts();
    const pick = products.filter((lv) => !isSent(lv.line) && fridgeSel.has(lv.line.id));
    const bad = pick.filter((lv) => fridgeMissing(lv.line).length);
    if (bad.length) {
      bad.forEach((lv) => fridgeEditing.add(lv.line.id));
      fridgeError = `${bad.map((lv) => lv.line.fridge_name || lv.line.raw_name || '상품').join(', ')}의 냉장고 정보(이름·수량·보관 방법)를 채워 주세요.`;
      renderFridge();
      return;
    }
    const unchecked = pick.filter((lv) => lv.fridge_ingredient_needs_check && !fridgeIngredients.get(lv.line.id));
    if (unchecked.length) {
      fridgeError = `${unchecked.map((lv) => lv.line.fridge_name || lv.line.raw_name || '상품').join(', ')}의 추천용 재료명을 확인해 주세요.`;
      renderFridge();
      return;
    }
    const keep = products.filter((lv) => isSent(lv.line)).map((lv) => lv.line.id);
    act(async () => {
      const expiry = Object.fromEntries(pick.filter((lv) => fridgeExpiry.has(lv.line.id)).map((lv) => [lv.line.id, fridgeExpiry.get(lv.line.id)]));
      const ingredient_names = Object.fromEntries(pick.filter((lv) => fridgeIngredients.has(lv.line.id)).map((lv) => [lv.line.id, fridgeIngredients.get(lv.line.id)]));
      const v = await api(`${API}/receipts/${r.id}/fridge`, { method: 'POST', body: { line_ids: [...keep, ...pick.map((lv) => lv.line.id)], expiry, ingredient_names } });
      fridgeOpen = false; fridgeEditing.clear(); fridgeExpiry.clear(); fridgeError = '';
      if (pick.length) tellHome('fridge');
      tellHome('top');
      return v;
    }, pick.length ? `${pick.length}개를 냉장고에 넣었어요.` : keep.length ? '바꾼 것 없이 닫았어요.' : '냉장고에 넣지 않았어요. 구매 기록은 그대로예요.');
  });
  $('fr-later').addEventListener('click', () => act(async () => {
    const v = await api(`${API}/receipts/${view.receipt.id}/fridge/later`, { method: 'POST' });
    fridgeOpen = false; fridgeEditing.clear(); fridgeError = '';
    return v;
  }, '냉장고에는 아직 넣지 않았어요. 아래 버튼으로 다시 고를 수 있어요.').then(() => tellHome('top')));
  $('fr-close').addEventListener('click', closeFridge);
  $('fridge-sheet').addEventListener('click', (e) => { if (e.target === e.currentTarget) closeFridge(); });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && fridgeOpen) closeFridge(); });

  // 되돌리기 어려운 동작은 한 번 더 확인
  function twoStep(label, explain, run, cls = 'secondary small') {
    const wrap = el('span', {});
    const btn = el('button', { type: 'button', class: cls }, label);
    btn.addEventListener('click', () => {
      wrap.replaceChildren(el('div', { class: 'confirm-box' }, el('p', { style: 'margin:0 0 8px' }, explain),
        el('div', { class: 'footer-actions' },
          el('button', { type: 'button', class: 'danger-btn small', onclick: run }, `${label} 확인`),
          el('button', { type: 'button', class: 'ghost small', onclick: () => wrap.replaceChildren(btn) }, '그만두기'))));
    });
    wrap.append(btn);
    return wrap;
  }

  // 확정 전에 확인할 것: 첫 번째 빠진 곳(영수증 정보 → 상품 순)을 펼치고, 그 상자로 스크롤해 테두리로 표시
  function lineIssue(l) {
    return l.kind === 'product' && (l.needs_check.some((name) => name !== '금액')
      || view.problems.some((p) => l.raw_name && p.includes(`'${l.raw_name}'`)));
  }
  function goToProblem() {
    const r = view.receipt;
    let target, focusEl;
    if (r.needs_check.length || (r.budget_amount === null && r.budget_excludes_non_food && view.lines.some(isNonFood))) {
      headerExpanded = true;
      render();
      target = $('header-card').querySelector('.head-card');
      focusEl = target.querySelector('input.missing, select.missing, [data-key="budget-include"]');
    } else {
      const lv = view.lines.find((x) => lineIssue(x.line));
      if (lv) {
        const l = lv.line;
        activeLineId = l.id;
        if (l.needs_check.length) expandedLines.add(l.id);
        render();
        target = $('lines').querySelector(`[data-line="${l.id}"]`);
        focusEl = target?.querySelector('input.missing, select.missing, [aria-invalid="true"], .cands button');
      }
    }
    if (!target) { toast(view.problems[0] || '확인할 칸을 찾지 못했어요.'); return; }
    target.classList.add('attention');
    setTimeout(() => target.classList.remove('attention'), 4000);
    if (EMBED) tellHome('scrollTo', { y: Math.max(target.getBoundingClientRect().top + window.scrollY - 24, 0) });
    else target.scrollIntoView({ block: 'center', behavior: 'smooth' });
    focusEl?.focus({ preventScroll: true });
    toast(view.problems[0]);
  }

  function renderFooter(r) {
    const out = [];
    if (editable()) {
      if (view.problems.length) out.push(el('div', { class: 'problems', role: 'status', id: 'problem-list' }, el('b', {}, `확정 전에 확인할 것 ${view.problems.length}개`), el('ul', {}, view.problems.map((p) => el('li', {}, p))),
        el('p', { class: 'problem-hint' }, '아래 저장 버튼을 누르면 확인할 칸으로 이동해요.')));
      // 확인할 것이 남아 있으면 저장 대신 첫 번째 빠진 칸으로 이동해 테두리로 표시
      const confirmBtn = el('button', { type: 'button', class: `primary${view.problems.length ? ' has-problems' : ''}`,
        'aria-describedby': view.problems.length ? 'problem-list' : null }, '구매 기록 확정');
      confirmBtn.addEventListener('click', () => view.problems.length ? goToProblem() : act(async () => {
        try {
          const res = await api(`${API}/receipts/${r.id}/confirm`, { method: 'POST', body: { request_id: confirmRequestId } });
          toast(res.message);
        } catch(error) {
          // Purchase and fridge registration are distinct existing transactions.
          // Observe committed status after an uncertain response; never repeat a
          // write here or claim that the fridge handoff also succeeded.
          const saved=await api(`${API}/receipts/${r.id}`).catch(()=>null);
          if (saved?.receipt.status!=='confirmed') throw error;
          fridgeAutoChecked=true;fridgeSel=null;fridgeOpen=true;
          tellHome('confirmed');tellHome('top');
          toast('구매 기록은 확정되어 있어요. 냉장고 등록 상태를 확인해 주세요.');
          return saved;
        }
        tellHome('confirmed');
        const next = await api(`${API}/receipts/${r.id}`);
        fridgeAutoChecked = true;
        fridgeSel = null; fridgeOpen = true; // 확정 직후 「냉장고에 넣을까요?」
        tellHome('top');
        return next;
      }));
      out.push(el('div', { class: 'footer-actions' }, confirmBtn,
        twoStep('이 영수증 삭제', '아직 아무것도 저장되지 않은 영수증이라 지우면 끝이에요. 사진과 입력한 내용이 사라져요.',
          async () => { try { await api(`${API}/receipts/${r.id}`, { method: 'DELETE' }); if (EMBED) tellHome('deleted'); else location.href = '/api/receipt/page'; } catch (e) { toast(e.message); } }, 'ghost')));
      out.push(el('p', { class: 'fine' }, '확정하면 식재료별 구매 기록과 선택한 금액으로 가계부 지출 1건이 저장돼요. 장보기는 연결한 항목의 구매 완료 수량만 바뀌어요.'));
    } else if (r.status === 'confirmed') {
      const products = view.lines.filter((lv) => lv.line.kind === 'product');
      const sent = products.filter((lv) => isSent(lv.line)).length;
      out.push(el('div', { class: 'footer-actions' },
        el('button', { type: 'button', class: 'primary', onclick: openFridge },
          r.fridge_decision ? `냉장고에 넣을 상품 다시 고르기 (${sent}/${products.length}개 넣음)` : '냉장고에 넣을 상품 고르기')));
      out.push(el('div', { class: 'footer-actions', style: 'margin-top:8px' },
        twoStep('정정하기', '이 영수증의 구매 기록·가계부 결제를 취소하고, 같은 내용으로 새 확인 화면을 열어요. 고친 뒤 다시 확정하면 돼요.',
          () => act(async () => { const v = await api(`${API}/receipts/${r.id}/correct`, { method: 'POST', body: { confirm: true } }); history.replaceState(null, '', `?id=${v.receipt.id}${EMBED ? '&embed=1' : ''}`); tellHome('confirmed'); tellHome('top'); confirmRequestId = null; return v; }, '정정용 확인 화면을 열었어요.')),
        twoStep('구매 기록 취소', '이 영수증으로 만든 구매 기록과 가계부 결제 1건을 모두 취소하고, 장보기 구매 완료 수량을 되돌려요. 기록은 「취소됨」으로 남아요.',
          () => act(async () => { const v=await api(`${API}/receipts/${r.id}/cancel`, { method: 'POST', body: { confirm: true } }); tellHome('confirmed');return v; }, '구매 기록을 취소했어요.'), 'danger-btn')));
    }
    $('footer').replaceChildren(...out);
  }

  // ---------- 시작 ----------
  const id = Number(params.get('id'));
  if (id) {
    $('loading').hidden = false;
    api(`${API}/receipts/${id}`).then((v) => { view = v; render(); })
      .catch((e) => { $('review').hidden = false; $('banners').replaceChildren(el('p', { class: 'banner warn' }, e.message)); })
      .finally(() => { $('loading').hidden = true; });
  } else showStart();
})();
