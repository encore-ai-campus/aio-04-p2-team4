// 에이밀 식비 가계부 화면: 남은 식비 / 소비 리포트(달력·막대) / 거래 내역 / 가계부 도우미 (값은 textContent로만 넣음)
(() => {
  'use strict';

  const API = '/api/budget';
  const $ = (id) => document.getElementById(id);
  const won = (n) => `${n.toLocaleString('ko-KR')}원`;
  const fmt = (n) => (Number.isInteger(n) ? String(n) : String(Math.round(n * 100) / 100));
  const monthOf = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
  const state = { month: monthOf(new Date()), summary: null, items: [], members: [] };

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
      location.href = '/api/profile/screen?next=' + encodeURIComponent(location.pathname + location.search);
      throw new Error('로그인이 필요해요.');
    }
    const data = await res.json().catch(() => null);
    if (!res.ok) {
      let detail = data && data.detail;
      if (Array.isArray(detail)) detail = detail.map((d) => String(d.msg).replace(/^Value error, /, '')).join(' ');
      throw new Error(detail || `요청을 처리하지 못했어요 (${res.status})`);
    }
    return data;
  }
  function todayISO() { const d = new Date(); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 10); }
  const fail = (msg, text) => { msg.textContent = text; msg.classList.add('error'); };
  let toastTimer;
  function toast(text) { $('toast').textContent = text; $('toast').hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(() => { $('toast').hidden = true; }, 3500); }

  // ---------- 시트 ----------
  let lastFocus = null;
  let recorder = null, recordingTimer = null;
  function openSheet(id) {
    closeSheets(true);
    lastFocus = document.activeElement;
    $(id).hidden = false; $('scrim').hidden = false; $('toast').hidden = true;
    setTimeout(() => ($(id).querySelector('input, .sheet-body button') || $(id).querySelector('[data-close]')).focus(), 30);
  }
  function closeSheets(silent) {
    if (recorder?.state === 'recording') recorder.stop();
    document.querySelectorAll('.sheet').forEach((s) => { s.hidden = true; });
    $('scrim').hidden = true;
    if (!silent && lastFocus && document.contains(lastFocus)) lastFocus.focus();
  }
  document.addEventListener('click', (e) => { if (e.target.closest('[data-close]')) closeSheets(); });
  $('scrim').addEventListener('click', () => closeSheets());
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !$('scrim').hidden) closeSheets(); });

  // ---------- 날짜 ----------
  const WEEKDAYS = '일월화수목금토';
  function localDate(iso) { const [y, m, d] = iso.split('-').map(Number); return new Date(y, m - 1, d); }
  function localISO(d) { return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; }
  const addDays = (d, n) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
  const fromMonday = (d) => (d.getDay() + 6) % 7;
  const dayText = (d) => `${d.getMonth() + 1}월 ${d.getDate()}일`;
  function rangeText(a, b) {
    if (localISO(a) === localISO(b)) return dayText(a);
    return a.getMonth() === b.getMonth() ? `${a.getMonth() + 1}월 ${a.getDate()}~${b.getDate()}일` : `${dayText(a)}~${dayText(b)}`;
  }
  function monthInfo() {
    const [y, m] = state.month.split('-').map(Number);
    const first = new Date(y, m - 1, 1), last = new Date(y, m, 0);
    return { first, last, days: last.getDate(), today: state.month === monthOf(new Date()) ? new Date().getDate() : null };
  }

  // ---------- 요약 ----------
  let loadSeq = 0;
  window.addEventListener('aimeal-data-changed',()=>load().catch(error=>toast(error.message)));
  async function load() {
    const seq = ++loadSeq;
    const [y, m] = state.month.split('-').map(Number);
    $('month-label').textContent = `${y}년 ${m}월`;
    $('next-month').disabled = state.month >= monthOf(new Date());
    const q = `month=${state.month}`;
    document.querySelector('.content').setAttribute('aria-busy', 'true');
    // DB 응답이 느려 요약·목록·리포트를 동시에 요청. 달력의 '미입력' 표시는 목록이 온 뒤에 그림
    const listReady = api(`${API}/expenses?${q}&include_cancelled=true`).then((list) => { if (seq === loadSeq) state.items = list.items; });
    const report = loadReport(listReady);
    try {
      const [summary] = await Promise.all([api(`${API}/summary?${q}`), listReady]);
      if (seq !== loadSeq) return; // 월을 빠르게 넘기면 마지막 응답만 표시
      state.summary = summary;
      renderSummary(summary);
      renderList(state.items);
    } finally {
      await report;
      if (seq === loadSeq) document.querySelector('.content').removeAttribute('aria-busy');
    }
  }

  function guideText(s, { days, today }) {
    if (s.remaining < 0) return today ? (days > today ? `이번 달이 ${days - today}일 남았어요` : '오늘이 이번 달 마지막 날이에요') : '';
    if (!today) return s.spent ? `하루 평균 ${won(Math.round(s.spent / days))} 썼어요` : '';
    const perDay = Math.floor(s.remaining / (days - today + 1) / 100) * 100;
    return perDay ? `하루 ${won(perDay)}씩 쓰면 월말까지 맞아요` : '예산을 거의 다 썼어요';
  }

  function renderSummary(s) {
    const info = monthInfo();
    const rate = Math.round(s.usage_rate);
    $('summary').classList.toggle('over', s.over_budget);
    $('left-label').textContent = s.remaining < 0 ? '예산보다 더 쓴 돈' : info.today ? '남은 식비' : '예산에서 남긴 돈';
    $('s-remaining').textContent = won(Math.abs(s.remaining));
    $('guide').textContent = guideText(s, info);
    $('s-spent').textContent = won(s.spent);
    $('s-rate').textContent = s.budget ? `(${rate}%)` : '';
    $('s-budget').textContent = won(s.budget);
    $('s-default').hidden = !s.budget_is_default;
    $('usage-fill').style.width = `${s.over_budget ? 100 : Math.min(s.usage_rate, 100)}%`;
    $('usage-bar').setAttribute('aria-label', `예산 사용률 ${rate}%`);
    $('usage-bar').title = info.today ? '세로선은 오늘 위치예요' : '';
    $('today-mark').hidden = !info.today;
    if (info.today) $('today-mark').style.left = `${info.today / info.days * 100}%`;
    $('unpriced').hidden = !s.unpriced_count;
    $('unpriced').textContent = `금액을 적지 않은 구매 ${s.unpriced_count}건은 쓴 돈에 들어가지 않았어요.`;
    $('expense-count').textContent = s.expense_count ? `${s.expense_count}건` : '';
  }

  // ---------- 낸 사람 (같은 냉장고를 쓰는 사람이 있을 때만 표시) ----------
  const payerName = (id) => state.members.find((m) => m.id === id)?.name || null;
  function payerOptions(selected) {
    const choices = state.members.filter((m) => m.active || m.id === selected);
    return [el('option', { value: '' }, '정하지 않음'), ...choices.map((m) => el('option', { value: m.id, selected: m.id === selected }, m.name))];
  }
  // 고르면 바로 저장. 실패하면 이전 값으로 되돌림
  function payerSelect(e) {
    const select = el('select', { 'aria-label': `${e.item_name} 낸 사람` }, payerOptions(e.paid_by));
    select.addEventListener('change', async () => {
      select.disabled = true;
      try {
        await api(`${API}/expenses/${e.id}`, { method: 'PATCH', body: { paid_by: select.value || null } });
        closeSheets(true); await load();
        toast(select.value ? `${payerName(select.value)} 님이 낸 걸로 바꿨어요.` : '낸 사람을 비웠어요.');
      } catch (err) { toast(err.message); select.value = e.paid_by || ''; select.disabled = false; }
    });
    return el('label', { class: 'payer' }, '낸 사람', select);
  }

  // ---------- 거래 내역 ----------
  const ICONS = {
    receipt: 'M6 3h12v18l-2-1.4-2 1.4-2-1.4-2 1.4-2-1.4L6 21zM9 8h6M9 12h6',
    shopping: 'M3 4h2.5l2 11h10l2-8H6.5M9 19.5h.01M16 19.5h.01',
    manual: 'M4 20l1-4L16 5l3 3L8 19zM14 7l3 3',
  };
  function kindIcon(kind) {
    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns, 'svg'), path = document.createElementNS(ns, 'path');
    svg.setAttribute('viewBox', '0 0 24 24'); svg.setAttribute('class', 'line-icon'); svg.setAttribute('aria-hidden', 'true');
    path.setAttribute('d', ICONS[kind]); svg.append(path);
    return svg;
  }

  // 영수증 상품별 구매 기록은 같은 영수증의 결제 1건 아래로 모음 (결제 거래가 없으면 따로 표시)
  function groupReceipts(items) {
    const groupKey = (e) => `${e.receipt_id}/${e.cancelled}`;
    const payments = new Map();
    for (const e of items) if (e.kind === 'receipt' && e.receipt_id && !payments.has(groupKey(e))) payments.set(groupKey(e), { expense: e, lines: [] });
    const rows = [];
    for (const e of items) {
      const payment = e.receipt_id ? payments.get(groupKey(e)) : null;
      if (payment && payment.expense === e) rows.push(payment);
      else if (payment && e.kind === 'shopping') payment.lines.push(e);
      else rows.push({ expense: e, lines: [] });
    }
    return rows;
  }

  function expenseTitle(e) {
    if (e.kind === 'receipt') return e.site?.trim() ? `${e.site.trim()}에서 장을 봤어요` : '영수증으로 장을 봤어요';
    return e.kind === 'shopping' ? `${e.item_name} ${fmt(e.quantity || 0)}${e.unit || ''}` : e.item_name;
  }

  function expenseRow({ expense: e, lines }) {
    const shop = e.kind === 'shopping';
    const name = expenseTitle(e);
    const kindText = e.kind === 'receipt' ? (lines.length ? `영수증, 품목 ${lines.length}개` : '영수증 결제')
      : shop ? (e.receipt_id ? '영수증 구매' : '장보기') : '직접 기록';
    const sub = el('span', { class: 'tl-sub' }, [kindText, e.amount === null ? null : payerName(e.paid_by), e.memo, e.cancelled ? '취소함' : null].filter(Boolean).join(', '));
    const right = e.amount_status === 'in_receipt' ? el('span', { class: 'tl-sub' }, '결제 총액에 포함')
      : e.amount === null ? el('span', { class: 'missing' }, e.cancelled ? '' : '금액 입력') : el('span', { class: 'amt num' }, won(e.amount));
    const row = el('button', { type: 'button', class: 'tl-item' },
      el('span', { class: 'tl-rail' }, kindIcon(e.kind)), el('span', { class: 'tl-main' }, el('span', { class: 'tl-name' }, name), sub), right);
    const box = el('div', { class: e.cancelled ? 'cancelled' : null }, row);
    if (!lines.length) { row.addEventListener('click', () => openDetail(e)); return box; }
    sub.append(el('span', { class: 'chev', 'aria-hidden': 'true' }));
    const detail = el('ul', { class: 'receipt-lines', hidden: true },
      lines.map((l) => el('li', {}, el('span', {}, l.item_name), el('span', {}, `${fmt(l.quantity || 0)}${l.unit || ''}`))),
      state.members.length && !e.cancelled ? el('li', {}, payerSelect(e)) : null,
      el('li', {}, el('a', { href: `/api/receipt/page?id=${e.receipt_id}` }, '영수증에서 보기')));
    row.setAttribute('aria-expanded', 'false');
    row.addEventListener('click', () => { detail.hidden = !detail.hidden; row.setAttribute('aria-expanded', String(!detail.hidden)); });
    box.append(detail);
    return box;
  }

  function renderList(items) {
    if (!items.length) { $('expense-list').replaceChildren(el('p', { class: 'empty' }, '아직 기록이 없어요. 지출을 적거나 영수증을 올리면 여기에 쌓여요.')); return; }
    const timeline = el('div', { class: 'tl' });
    let day = null;
    for (const row of groupReceipts(items)) {
      const iso = row.expense.spent_on;
      if (!day || day.dataset.day !== iso) {
        day = el('div', { class: 'tl-day', 'data-day': iso }, el('h3', { class: 'tl-date' }, el('span', { class: 'tl-rail' }, el('i', { class: 'tl-dot' })), dayText(localDate(iso))));
        timeline.append(day);
      }
      day.append(expenseRow(row));
    }
    $('expense-list').replaceChildren(timeline);
  }

  function showDay(iso) {
    document.querySelectorAll('.tl-day').forEach((node) => {
      const on = node.dataset.day === iso;
      node.classList.toggle('selected', on);
      if (on) node.scrollIntoView({ block: 'center', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
    });
  }

  // ---------- 거래 상세 ----------
  function openDetail(e) {
    const shop = e.kind === 'shopping';
    if (e.receipt_id) {
      // 영수증 거래는 영수증 단위로만 정정·취소 (결제 총액 1건과 상품별 구매 기록이 어긋나지 않게)
      $('detail-title').textContent = expenseTitle(e);
      $('detail-sub').textContent = `${e.spent_on} · ${e.kind === 'receipt' ? '영수증 실제 결제 총액' : '영수증 구매 (결제 총액에 포함)'}${e.cancelled ? ' · 취소됨' : ''}`;
      $('detail-body').replaceChildren(
        e.raw_name ? el('p', { class: 'fine' }, `영수증 원문: ${e.raw_name}`) : '',
        state.members.length && e.kind === 'receipt' && !e.cancelled ? payerSelect(e) : '',
        el('p', { class: 'fine' }, '영수증으로 기록한 거래는 영수증 화면에서 정정·취소해요.'),
        el('div', { class: 'actions' }, el('a', { class: 'primary', href: `/api/receipt/page?id=${e.receipt_id}`, style: 'display:inline-flex;align-items:center;justify-content:center;text-decoration:none' }, '영수증에서 보기')));
      return openSheet('detail-sheet');
    }
    $('detail-title').textContent = shop ? `${e.item_name} ${fmt(e.quantity || 0)}${e.unit || ''}` : e.item_name;
    $('detail-sub').textContent = `${e.spent_on} · ${shop ? '장보기 구매 (에이밀 기록)' : '직접 기록'}${e.cancelled ? ' · 취소됨' : ''}`;
    if (e.cancelled) {
      $('detail-body').replaceChildren(el('p', { class: 'fine' }, '취소한 거래예요. 지출 합계에 들어가지 않아요.'));
      return openSheet('detail-sheet');
    }
    const msg = el('p', { class: 'form-msg', role: 'status' });
    let armed = false;
    const cancel = el('button', { type: 'button', class: 'danger-btn' }, '거래 취소');
    cancel.addEventListener('click', async () => {
      if (!armed) { armed = true; cancel.textContent = '한 번 더 누르면 취소돼요'; msg.textContent = shop ? '장보기 구매 완료 수량도 되돌려요.' : '지출 합계에서 빠져요.'; return; }
      try { await api(`${API}/expenses/${e.id}/cancel`, { method: 'POST' }); closeSheets(true); await load(); toast('거래를 취소했어요.'); }
      catch (err) { fail(msg, err.message); }
    });
    const form = el('form', {},
      el('label', {}, '금액 (원)', el('input', { name: 'amount', type: 'number', min: '0', max: '100000000', step: '1', inputmode: 'numeric', required: true, value: e.amount ?? '' })),
      msg,
      el('div', { class: 'actions' }, el('button', { type: 'submit', class: 'primary' }, e.amount === null ? '금액 입력' : '금액 수정'), cancel));
    form.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      msg.className = 'form-msg';
      const raw = String(new FormData(form).get('amount')).trim();
      if (!/^\d+$/.test(raw)) return fail(msg, '금액은 원 단위 숫자만 입력해 주세요.');
      try { await api(`${API}/expenses/${e.id}`, { method: 'PATCH', body: { amount: Number(raw) } }); closeSheets(true); await load(); toast('금액을 저장했어요.'); }
      catch (err) { fail(msg, err.message); }
    });
    $('detail-body').replaceChildren(...(state.members.length && e.amount !== null ? [payerSelect(e)] : []), form);
    openSheet('detail-sheet');
  }

  // ---------- 예산 / 직접 기록 ----------
  $('open-budget').addEventListener('click', () => {
    $('budget-form').amount.value = state.summary ? state.summary.budget : '';
    $('budget-msg').textContent = '';
    openSheet('budget-sheet');
  });
  $('budget-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const msg = $('budget-msg'); msg.className = 'form-msg';
    const raw = String(e.currentTarget.amount.value).trim();
    if (!/^\d+$/.test(raw)) return fail(msg, '예산은 원 단위 숫자만 입력해 주세요.');
    try {
      const s = await api(`${API}/monthly?month=${state.month}`, { method: 'PUT', body: { amount: Number(raw) } });
      closeSheets(true); await load();
      toast(`예산을 저장했어요. 남은 식비 ${s.remaining < 0 ? `${won(-s.remaining)} 초과` : won(s.remaining)}`);
    } catch (err) { fail(msg, err.message); }
  });
  $('open-expense').addEventListener('click', () => {
    const f = $('expense-form'); f.reset(); f.spent_on.value = todayISO(); f.spent_on.max = todayISO();
    $('expense-payer').hidden = !state.members.length;
    f.paid_by.replaceChildren(...payerOptions(null));
    $('expense-msg').textContent = '';
    openSheet('expense-sheet');
  });
  $('expense-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const f = e.currentTarget; const msg = $('expense-msg'); msg.className = 'form-msg span-2';
    const raw = String(f.amount.value).trim();
    if (!/^\d+$/.test(raw)) return fail(msg, '금액은 원 단위 숫자만 입력해 주세요.');
    const btn = f.querySelector('button[type=submit]'); btn.disabled = true;
    try {
      await api(`${API}/expenses`, { method: 'POST', body: { item_name: f.item_name.value.trim(), amount: Number(raw), spent_on: f.spent_on.value, memo: f.memo.value.trim() || null, paid_by: f.paid_by.value || null } });
      closeSheets(true); state.month = f.spent_on.value.slice(0, 7); resetAnchor(); await load(); toast('지출을 기록했어요.');
    } catch (err) { fail(msg, err.message); }
    btn.disabled = false;
  });

  function shift(delta) {
    const [y, m] = state.month.split('-').map(Number);
    state.month = monthOf(new Date(y, m - 1 + delta, 1));
    resetAnchor();
    load().catch((e) => toast(e.message));
  }
  $('prev-month').addEventListener('click', () => shift(-1));
  $('next-month').addEventListener('click', () => shift(1));

  // ---------- 기간별 소비 리포트 (월: 달력 + 주별 막대 / 주: 요일별 막대 / 일: 구매처별) ----------
  const reportState = { period: 'month', anchor: todayISO() };
  let reportSeq = 0;
  // 일·주는 보고 있는 달의 마지막 날(이번 달이면 오늘)부터 시작
  function resetAnchor() { const { last, today } = monthInfo(); reportState.anchor = today ? todayISO() : localISO(last); }
  function reportFailed(error) {
    $('report-spent').textContent = '';
    $('report-compare').textContent = `리포트를 불러오지 못했어요: ${error.message}`;
    $('report-graphs').replaceChildren();
  }
  function shiftReport(delta) {
    const next = localISO(addDays(localDate(reportState.anchor), reportState.period === 'week' ? delta * 7 : delta));
    reportState.anchor = next > todayISO() ? todayISO() : next;
    loadReport();
  }

  function calendar(amounts) {
    const { first, days } = monthInfo();
    const max = Math.max(1, ...amounts.values());
    const missing = new Set((state.items || []).filter((e) => !e.cancelled && e.amount_status === 'missing').map((e) => e.spent_on));
    const grid = el('div', { class: 'calendar num' }, [...'월화수목금토일'].map((w) => el('span', {}, w)));
    for (let i = 0; i < days; i++) {
      const date = addDays(first, i), iso = localISO(date), amount = amounts.get(iso) || 0, miss = !amount && missing.has(iso);
      const cell = el('button', {
        type: 'button',
        class: [amount && `l${Math.ceil(amount / max * 3)}`, miss && 'miss', iso === todayISO() && 'today'].filter(Boolean).join(' '),
        disabled: !amount && !miss,
        'aria-label': `${dayText(date)} ${amount ? won(amount) : miss ? '금액 미입력' : '지출 없음'}`,
      }, el('b', {}, i + 1), el('em', {}, amount ? compact(amount) : miss ? '미입력' : ''));
      if (i === 0) cell.style.gridColumnStart = fromMonday(date) + 1;
      cell.addEventListener('click', () => {
        const wasSelected = cell.classList.contains('selected');
        grid.querySelectorAll('.selected').forEach((c) => c.classList.remove('selected'));
        cell.classList.toggle('selected', !wasSelected);
        showDay(wasSelected ? null : iso);
      });
      grid.append(cell);
    }
    return grid;
  }
  // 좁은 칸에 들어가도록 100만 원부터는 만 원 단위로 (정확한 금액은 거래 내역과 읽기 이름에 있음)
  const compact = (n) => (n >= 1000000 ? `${Math.round(n / 10000).toLocaleString('ko-KR')}만` : n.toLocaleString('ko-KR'));

  function bars(groups) {
    const max = Math.max(1, ...groups.map((g) => g.amount));
    return el('div', { class: 'bars num' }, groups.map((g) => {
      const fill = el('i');
      fill.style.height = g.amount ? `${Math.max(3, Math.round(g.amount / max * 84))}px` : '0';
      const text = `${g.name} ${won(g.amount)}`;
      return el('button', { type: 'button', class: g.now ? 'now' : null, title: text, 'aria-label': text, disabled: !g.amount || !g.iso, onclick: () => showDay(g.iso) },
        el('em', {}, g.amount ? compact(g.amount) : ''), fill, el('span', {}, g.label));
    }));
  }
  // 달력의 한 줄(월~일)과 같은 묶음
  function weekGroups(amounts) {
    const { first, days } = monthInfo(), groups = [];
    for (let i = 0; i < days; i++) {
      const date = addDays(first, i);
      if (i === 0 || fromMonday(date) === 0) groups.push({ from: date, amount: 0 });
      const g = groups[groups.length - 1];
      g.to = date; g.amount += amounts.get(localISO(date)) || 0; g.now = g.now || localISO(date) === todayISO();
    }
    return groups.map((g) => ({ ...g, name: rangeText(g.from, g.to), label: g.from.getDate() === g.to.getDate() ? `${g.from.getDate()}일` : `${g.from.getDate()}~${g.to.getDate()}일` }));
  }
  function dayGroups(start, amounts) {
    return Array.from({ length: 7 }, (_, i) => {
      const date = addDays(start, i), iso = localISO(date), now = iso === todayISO();
      return { iso, now, amount: amounts.get(iso) || 0, name: dayText(date), label: now ? '오늘' : WEEKDAYS[date.getDay()] };
    });
  }
  function storeList(stores, limit = 5) {
    const max = Math.max(1, ...stores.map((s) => s.amount));
    return el('ul', { class: 'stores' }, stores.slice(0, limit).map((s) => {
      const fill = el('i');
      fill.style.width = `${s.amount / max * 100}%`;
      return el('li', {}, el('span', { title: s.label }, s.label), el('span', {}, fill), el('b', { class: 'num' }, won(s.amount)));
    }));
  }

  async function loadReport(listReady = null) {
    const seq = ++reportSeq, { period } = reportState;
    const anchor = period === 'month' ? `${state.month}-01` : reportState.anchor;
    $('report').setAttribute('aria-busy', 'true');
    try {
      const [r] = await Promise.all([api(`${API}/report?period=${period}&anchor=${anchor}`), listReady]);
      if (seq === reportSeq) renderReport(r, period);
    } catch (error) { if (seq === reportSeq) reportFailed(error); }
    if (seq === reportSeq) $('report').removeAttribute('aria-busy');
  }
  function renderReport(r, period) {
    const start = localDate(r.start);
    $('report-nav').hidden = period === 'month';
    $('report-range').textContent = period === 'day' ? `${dayText(start)} ${WEEKDAYS[start.getDay()]}요일` : rangeText(start, addDays(start, 6));
    $('report-next').disabled = localISO(period === 'week' ? addDays(start, 6) : start) >= todayISO();
    $('report-spent').textContent = `${won(r.spent)} 썼어요`;
    const before = period === 'day' ? '전날' : rangeText(localDate(r.previous_start), localDate(r.previous_end));
    $('report-compare').textContent = !r.previous_spent ? `${before}에는 쓴 돈이 없어요`
      : r.change ? `${before}보다 ${won(Math.abs(r.change))} ${r.change > 0 ? '더' : '덜'} 썼어요` : `${before}에도 같은 금액을 썼어요`;
    const amounts = new Map(r.by_day.map((d) => [d.label, d.amount]));
    const out = [];
    if (period === 'month') {
      out.push(calendar(amounts));
      if (r.spent) out.push(el('h3', { class: 'caption' }, '주별 지출'), bars(weekGroups(amounts)));
    } else if (period === 'week' && r.spent) out.push(bars(dayGroups(start, amounts)));
    if (r.spent) out.push(el('h3', { class: 'caption' }, '구매처별'), storeList(r.by_store));
    if (r.spent && r.by_member?.length) out.push(el('h3', { class: 'caption' }, '낸 사람별'), storeList(r.by_member, r.by_member.length));
    $('report-graphs').replaceChildren(...out);
  }
  document.querySelectorAll('[data-period]').forEach((button) => button.addEventListener('click', () => {
    reportState.period = button.dataset.period; resetAnchor();
    document.querySelectorAll('[data-period]').forEach((b) => b.setAttribute('aria-pressed', String(b === button)));
    loadReport();
  }));
  // 일·주·월을 아이콘 버튼 하나로: 누를 때마다 다음 기간으로 (2026-12-11)
  const PERIODS = [['month', '월'], ['day', '일'], ['week', '주']];
  function syncPeriodToggle() {
    const i = PERIODS.findIndex(([p]) => p === reportState.period), [, now] = PERIODS[i], [, next] = PERIODS[(i + 1) % PERIODS.length];
    $('period-toggle-text').textContent = now;
    $('period-toggle').setAttribute('aria-label', `조회 기간: ${now}. 누르면 ${next}로 바꿔요`);
  }
  $('period-toggle')?.addEventListener('click', () => {
    const i = PERIODS.findIndex(([p]) => p === reportState.period), [next] = PERIODS[(i + 1) % PERIODS.length];
    document.querySelector(`[data-period="${next}"]`).click();
    syncPeriodToggle();
  });
  $('report-prev').addEventListener('click', () => shiftReport(-1));
  $('report-next').addEventListener('click', () => shiftReport(1));

  // ---------- 가계부 도우미: 조회는 즉시, 기록과 정정은 사용자 확인 후 ----------
  function agentBubble(text, kind = 'bot') {
    const bubble = el('p', { class: `agent-bubble ${kind}` }, text);
    $('agent-log').append(bubble);
    $('agent-log').scrollTop = $('agent-log').scrollHeight;
    return bubble;
  }
  const agentHistory = []; // 최근 대화. LLM이 이어서 이해할 때만 쓰고 저장하지 않음
  api('/api/budget/status').then((s) => {
    if (s.assistant === 'llm') agentBubble('AI가 문장을 이해하도록 말씀하신 내용과 최근 대화를 외부 AI 서비스로 보내요. 카드번호 같은 개인정보는 말하지 마세요.');
  }).catch(() => {});
  async function sendAgent(text) {
    agentBubble(text, 'user');
    const response = await api(`${API}/agent/message`, { method: 'POST', body: { text, history: agentHistory } });
    agentBubble(response.message);
    agentHistory.push({ role: 'user', text }, { role: 'assistant', text: response.status === 'clarify' ? response.message.slice(0, 500) : '(처리함)' });
    agentHistory.splice(0, agentHistory.length - 6);
    if (response.status === 'confirmation' && response.token) {
      const actions = el('div', { class: 'agent-confirm' });
      const yes = el('button', { type: 'button', class: 'primary' }, '확인하고 반영');
      const no = el('button', { type: 'button', class: 'secondary' }, '취소');
      yes.addEventListener('click', async () => {
        yes.disabled = true; no.disabled = true;
        try { const result = await api(`${API}/agent/confirm/${encodeURIComponent(response.token)}`, { method: 'POST' }); agentBubble(result.message); await load(); }
        catch (error) { agentBubble(error.message); }
        actions.remove();
      });
      no.addEventListener('click', () => { actions.remove(); agentBubble('반영하지 않았어요.'); });
      actions.append(yes, no); $('agent-log').append(actions);
    }
    $('agent-log').scrollTop = $('agent-log').scrollHeight;
  }
  $('open-agent').addEventListener('click', () => openSheet('agent-sheet'));
  $('composer-mic').addEventListener('click', () => { openSheet('agent-sheet'); $('agent-mic').click(); });
  $('agent-form').addEventListener('submit', async (event) => {
    event.preventDefault(); const input = $('agent-text'); const text = input.value.trim(); if (!text) return;
    input.value = ''; const button = event.currentTarget.querySelector('[type=submit]'); button.disabled = true;
    try { await sendAgent(text); } catch (error) { agentBubble(error.message); }
    button.disabled = false;
  });
  document.querySelectorAll('[data-agent-example]').forEach((button) => button.addEventListener('click', () => {
    $('agent-text').value = button.dataset.agentExample; $('agent-text').focus();
  }));
  $('agent-mic').addEventListener('click', async () => {
    if (recorder?.state === 'recording') { recorder.stop(); return; }
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) { agentBubble('이 브라우저에서는 음성 녹음을 사용할 수 없어요. 직접 입력해 주세요.'); return; }
    let stream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); }
    catch { agentBubble('마이크 권한을 확인하거나 직접 입력해 주세요.'); return; }
    const type = MediaRecorder.isTypeSupported('audio/webm') ? 'audio/webm' : MediaRecorder.isTypeSupported('audio/mp4') ? 'audio/mp4' : '';
    recorder = new MediaRecorder(stream, type ? { mimeType: type } : undefined);
    const chunks = []; $('agent-mic').classList.add('listening'); agentBubble('듣고 있어요. 다시 누르면 녹음을 마칩니다.');
    recorder.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
    recorder.onstop = async () => {
      clearTimeout(recordingTimer); $('agent-mic').classList.remove('listening'); stream.getTracks().forEach((track) => track.stop());
      const audio = new Blob(chunks, { type: recorder.mimeType || type || 'audio/webm' }); recorder = null;
      if (!audio.size) return;
      const form = new FormData(); form.append('file', audio, `speech.${audio.type.includes('mp4') ? 'mp4' : 'webm'}`);
      try { const res = await fetch('/api/speech/transcribe', { method: 'POST', body: form }); const data = await res.json(); if (!res.ok) throw new Error(data.detail || '음성을 변환하지 못했어요.'); $('agent-text').value = data.text; $('agent-text').focus(); }
      catch (error) { agentBubble(error.message); }
    };
    recorder.start(); recordingTimer = setTimeout(() => { if (recorder?.state === 'recording') recorder.stop(); }, 8000);
  });

  // 구성원 이름은 한 번만 불러옴. 로그인 전이거나 실패하면 낸 사람 없이 표시
  api(`${API}/members`).then((members) => {
    state.members = members;
    if (members.length && state.summary) renderList(state.items);
  }).catch(() => {});
  window.addEventListener('pageshow',event=>{
    if (event.persisted) load().catch(error=>{toast(error.message);reportFailed(error);});
  });
  load().catch((e) => { $('expense-list').replaceChildren(el('p', { class: 'empty' }, `불러오지 못했어요: ${e.message}`)); reportFailed(e); });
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
