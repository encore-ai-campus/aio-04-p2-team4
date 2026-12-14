"use strict";

// 이 파일은 사진 인식 화면에서 영수증·제품 라벨을 확인하는 흐름을 맡습니다.
const RECEIPT_STEPS = '<ol class="rcpt-steps" aria-label="확인 순서"><li><span>1</span>영수증 원문</li><li><span>2</span>장보기 연결</li><li><span>3</span>구매처·수량</li><li>확정 후 냉장고 확인</li></ol>';
const RECEIPT_PRIVACY = '<p class="rcpt-fine">사진은 AI로 보내 상품·수량·금액을 읽어요. 전화·주소·카드번호는 적지 않게 하지만, 개인정보는 가리고 찍어 주세요.</p>';

const PHOTO_STEPS = ['사진 올리기', '사진 종류 구분', 'AI가 내용 읽기', '확인 화면 열기'];

function showLoadingCard(container, steps, stage, started = Date.now()) {
  let box = container.querySelector(':scope > .rcpt-loading');
  if (!box) {
    box = document.createElement('div');
    box.className = 'rcpt-loading';
    box.setAttribute('role', 'status'); box.setAttribute('aria-live', 'polite');
    box.innerHTML = '<span class="rcpt-spinner" aria-hidden="true"></span><strong></strong><ol class="rcpt-loading-steps"></ol>' +
      '<p class="rcpt-fine">보통 10~20초 걸려요 · <span class="rcpt-elapsed">0</span>초</p>';
    container.prepend(box);
    const tick = () => {
      if (!box.isConnected) { clearInterval(Number(box.dataset.timer)); return; }
      box.querySelector('.rcpt-elapsed').textContent = Math.max(Math.round((Date.now() - started) / 1000), 0);
    };
    tick();
    box.dataset.timer = setInterval(tick, 1000);
  }
  box.querySelector('strong').textContent = steps[stage] + ' 중이에요…';
  box.querySelector('.rcpt-loading-steps').innerHTML = steps.map((name, index) =>
    '<li class="' + (index < stage ? 'done' : index === stage ? 'now' : '') + '"' + (index === stage ? ' aria-current="step"' : '') + '>' + name + '</li>').join('');
  return box;
}

function removeLoadingCard(container) {
  const box = container?.querySelector(':scope > .rcpt-loading');
  if (box) { clearInterval(Number(box.dataset.timer)); box.remove(); }
}

function readFileAsDataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(new Error('이미지를 읽을 수 없습니다.'));
    reader.readAsDataURL(file);
  });
}

// 사진(있으면 AI가 직접 읽음) + 메인 인식 결과(AI를 못 쓸 때 사용)로 확인 전 영수증을 만들고, 확인 화면을 패널 안에 띄움
async function showAutoReceiptResult(result, session, started) {
  const {root, file} = session;
  showLoadingCard(root, PHOTO_STEPS, 2, started);
  const body = {text: result.text || '', items: (result.items || []).slice(0,100).map(item => ({
    name: String(item.name || '').trim().slice(0,100) || '상품',
    amount: Number(item.amount) > 0 ? Math.min(Number(item.amount), 10000) : null,
    unit: item.unit ? String(item.unit).slice(0,10) : null,
    total: Number.isInteger(item.total) && item.total >= 0 ? item.total : null}))};
  if (file && ['image/jpeg','image/png','image/webp'].includes(file.type)) {
    body.image_base64 = await readFileAsDataUrl(file);
    body.content_type = file.type;
  }
  if (!currentPhotoAnalysis(session)) return;
  const response = await fetch('/api/receipt/receipts/from-photo', {method:'POST', credentials:'same-origin',
    headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
  const data = await response.json().catch(() => ({}));
  if (!currentPhotoAnalysis(session)) return;
  if (!response.ok) {
    const detail = Array.isArray(data.detail) ? data.detail.map(d => String(d.msg)).join(' ') : data.detail;
    throw new Error(detail || '확인 화면을 만들지 못했어요.');
  }
  showLoadingCard(root, PHOTO_STEPS, 3, started);
  $('#photo-analysis-guide').hidden = true;
  $('#auto-photo-actions').hidden = true;
  $('#auto-photo-status').hidden = true;
  mountReceiptFrame(root, data.receipt.id);
  const engine = String(data.receipt.recognizer || '');
  notify(engine.endsWith('-vision') ? 'AI가 영수증을 읽었어요. 상품·수량·금액을 확인해 주세요.' : 'AI로 읽지 못해 글자 인식 결과를 보여 드려요. 상품을 꼭 확인해 주세요.');
}

function mountReceiptFrame(container, id) {
  const frame = document.createElement('iframe');
  frame.className = 'rcpt-frame';
  frame.title = '영수증 확인';
  frame.src = '/api/receipt/page?id=' + id + '&embed=1';
  frame.hidden = true;
  frame.addEventListener('load', () => {
    // 같은 주소에서 띄우므로 내용 높이에 맞춰 늘림 (패널 안에서 한 번에 스크롤)
    const doc = frame.contentDocument;
    if (!doc) return;
    removeLoadingCard(container);
    frame.hidden = false;
    const fit = () => { frame.style.height = Math.max(doc.body.scrollHeight, 200) + 'px'; };
    fit();
    new ResizeObserver(fit).observe(doc.body);
  });
  container.append(frame);
}

// 확인 화면(iframe)이 보내는 알림: 안내 문구, 위로 이동, 냉장고 반영, 삭제
window.addEventListener('message', event => {
  if (event.origin !== location.origin || event.data?.type !== 'aimeal-receipt') return;
  const frame = document.querySelector('.rcpt-frame');
  if (!frame || event.source !== frame.contentWindow) return;
  const {event: name, text, y} = event.data;
  // 확인할 칸으로 이동: iframe 안 위치(y)를 홈 화면 스크롤로 바꿈 (머리글에 가리지 않게 조금 위로)
  if (name === 'scrollTo' && Number.isFinite(y)) window.scrollTo({top: frame.getBoundingClientRect().top + window.scrollY + y - 120, behavior: 'smooth'});
  if (name === 'toast' && text) notify(String(text));
  if (name === 'top') frame.scrollIntoView({block:'start', behavior:'smooth'});
  if (name === 'fridge' || name === 'confirmed') loadState().catch(error => notify(error.message));
  if (name === 'deleted') {
    const source = photoAnalysisSession?.source;
    notify('영수증을 지웠어요. 다른 사진을 올릴 수 있어요.');
    openPanel(source === 'camera' ? 'camera' : 'attachment');
  }
});
