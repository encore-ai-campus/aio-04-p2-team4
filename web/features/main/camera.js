"use strict";

// Camera permission is requested only from a user action, never on page load.
let cameraSession = null;

function releaseCameraStream(session) {
  session.stream?.getTracks().forEach(track => track.stop());
  session.stream = null;
  session.video.srcObject = null;
  session.video.hidden = true;
  session.form?.classList.remove('live');
  session.capture.disabled = true;
}

function stopCameraCapture() {
  const session = cameraSession;
  cameraSession = null; // Also invalidates a permission request still in flight.
  if (!session) return;
  releaseCameraStream(session);
}

function showCameraInput() {
  stopCameraCapture();
  const captureIcon = $('.tools [data-panel="camera"] svg').outerHTML;
  // 기능은 메인 그대로, 화면 구성은 영수증 확인 화면 디자인(점선 카드·안내 문구·단계 표시)
  showPanel('사진 촬영', '<div class="rcpt rcpt-center camera-panel"><p class="detail">사진을 촬영하면 식재료·영수증·제품 라벨을 자동으로 구분해 인식해요. 결과를 수정한 뒤 등록해 주세요.</p>' +
    RECEIPT_STEPS +
    '<div class="rcpt-camera" id="service-image">' +
    '<video id="camera-video" class="rcpt-video" width="640" height="480" autoplay muted playsinline aria-label="카메라 미리보기" hidden></video>' +
    '<svg class="rcpt-camera-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 8h3l2-3h6l2 3h3v11H4zM12 17a4 4 0 1 0 0-8 4 4 0 0 0 0 8z"/></svg>' +
    '<p class="status" id="camera-status" role="status">카메라 시작을 누르면 촬영할 수 있어요.</p>' +
    '<div class="rcpt-actions"><button class="button-text rcpt-secondary" id="camera-start" type="button">카메라 시작</button>' +
    '<button class="primary" id="camera-capture" type="button" disabled>' + captureIcon + '촬영하기</button></div>' +
    '</div>' +
    '<p class="rcpt-fine">사진은 JPG·PNG·WEBP, 8MB 이하로 인식해요. 촬영 사진은 AI로 보내 종류를 자동 구분해요.</p>' +
    RECEIPT_PRIVACY + '</div>');
  const form = $('#service-image');
  const session = {
    form, video:$('#camera-video'),
    status:$('#camera-status'), start:$('#camera-start'), capture:$('#camera-capture'),
    stream:null, opening:false, requestId:0
  };
  cameraSession = session;
  session.video.muted = true;
  session.start.addEventListener('click', startCameraCapture);
  session.capture.addEventListener('click', () => takeCameraPhoto(session));
}

async function startCameraCapture() {
  const session = cameraSession;
  if (!session?.form.isConnected || session.opening || session.stream) return;
  if (!navigator.mediaDevices?.getUserMedia) {
    session.status.textContent = '이 환경에서는 카메라를 사용할 수 없어요. HTTPS 또는 localhost에서 카메라 지원 브라우저로 접속해 주세요.';
    return;
  }
  session.opening = true;
  const requestId = ++session.requestId;
  session.start.disabled = true;
  session.start.setAttribute('aria-busy', 'true');
  session.status.textContent = '카메라를 여는 중이에요. 권한 요청이 나타나면 허용해 주세요.';
  try {
    const stream = await navigator.mediaDevices.getUserMedia({
      video:{facingMode:{ideal:'environment'}, width:{ideal:1280}, height:{ideal:960}},
      audio:false
    });
    if (cameraSession !== session || !session.form.isConnected || requestId !== session.requestId) {
      stream.getTracks().forEach(track => track.stop());
      return;
    }
    session.stream = stream;
    session.video.srcObject = stream;
    session.video.hidden = false;
    await session.video.play();
    if (cameraSession !== session || !session.form.isConnected || session.stream !== stream || requestId !== session.requestId) return;
    session.capture.disabled = false;
    session.status.textContent = '사진이 잘 보이도록 맞춰 주세요.';
    session.form.classList.add('live');
    session.start.hidden = true;
  } catch (error) {
    if (cameraSession !== session || !session.form.isConnected || requestId !== session.requestId) return;
    releaseCameraStream(session);
    const messages = {
      NotAllowedError:'카메라 권한이 허용되지 않았어요. 브라우저에서 카메라를 허용한 뒤 다시 시도해 주세요.',
      NotFoundError:'사용할 수 있는 카메라가 없어요. 카메라를 연결한 뒤 다시 시도해 주세요.',
      NotReadableError:'카메라를 사용할 수 없어요. 다른 앱에서 사용 중인지 확인해 주세요.'
    };
    session.status.textContent = messages[error.name] || '카메라를 열지 못했어요. 연결과 권한을 확인한 뒤 다시 시도해 주세요.';
    session.start.hidden = false;
    session.start.textContent = '카메라 다시 시도';
  } finally {
    if (requestId === session.requestId) {
      session.opening = false;
      session.start.disabled = false;
      session.start.removeAttribute('aria-busy');
    }
  }
}

function takeCameraPhoto(session) {
  if (cameraSession !== session || !session.stream || session.capture.disabled) return;
  const {videoWidth:width, videoHeight:height} = session.video;
  if (!width || !height) { session.status.textContent = '카메라가 준비되면 다시 촬영해 주세요.'; return; }
  session.capture.disabled = true;
  const canvas = document.createElement('canvas');
  canvas.width = width; canvas.height = height;
  try {
    canvas.getContext('2d').drawImage(session.video, 0, 0, width, height);
  } catch {
    session.capture.disabled = false;
    session.status.textContent = '사진을 만들지 못했어요. 다시 촬영해 주세요.';
    return;
  }
  canvas.toBlob(async blob => {
    if (cameraSession !== session || !session.form.isConnected) return;
    if (!blob) { session.capture.disabled = false; session.status.textContent = '사진을 만들지 못했어요. 다시 촬영해 주세요.'; return; }
    if (blob.size > 8*1024*1024) { session.capture.disabled = false; session.status.textContent = '사진 크기가 너무 커요. 카메라 해상도를 낮추고 다시 촬영해 주세요.'; return; }
    const file = new File([blob], 'aimeal-camera.jpg', {type:'image/jpeg'});
    // Both entry points use one automatic classification/recognition pipeline.
    await analyzePhotoFile(file,{source:'camera'});
  }, 'image/jpeg', .9);
}

window.addEventListener('pagehide', stopCameraCapture);
