"use strict";

// Voice transcription only fills the shared composer. Sending remains a user action.
let voiceSession = null;
let voiceReturnRoute = 'home';
const voiceLimit = 30;

function releaseVoiceMedia(session) {
  clearInterval(session.timer);
  session.stream?.getTracks().forEach(track => track.stop());
  session.stream = null;
}

function stopVoiceCapture() {
  const session = voiceSession;
  voiceSession = null; // Invalidates permission requests and late transcription replies.
  if (!session) return;
  session.phase = 'cancelled';
  if (session.recorder?.state === 'recording') session.recorder.stop();
  releaseVoiceMedia(session);
  session.chunks = [];
}

function openVoiceInput() {
  if (!authenticatedUser) { navigate('account'); notify('음성 질문을 사용하려면 로그인해 주세요.'); return; }
  if (chatPending || conversationLoading) { notify('대화를 불러오거나 답변하는 중이에요. 잠시 후 다시 눌러 주세요.'); return; }
  voiceReturnRoute = location.hash === '#chat' ? 'chat' : 'home';
  showMenuPreview(false);
  navigate('voice');
  startVoiceCapture();
}

function showVoiceInput() {
  showPanel('음성 질문', `
    <div id="voice-controls">
      <p class="detail">질문을 말한 뒤 정지를 눌러 주세요. 인식한 내용은 입력창에서 수정하고 직접 보낼 수 있어요.</p>
      <p class="status" id="voice-status" role="status">녹음을 누르면 마이크를 켭니다.</p>
      <div class="voice-meter">
        <progress id="voice-progress" max="${voiceLimit}" value="0" aria-label="녹음 진행 시간"></progress>
        <p class="detail"><span id="voice-time">0초</span> / 최대 ${voiceLimit}초</p>
      </div>
      <div class="voice-actions">
        <button class="primary" id="voice-start" type="button">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0m-7 7v3m-3 0h6"/></svg>
          녹음
        </button>
        <button class="primary" id="voice-stop" type="button" disabled>
          <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><rect x="5" y="5" width="14" height="14" rx="2"/></svg>
          정지
        </button>
        <button class="primary" id="voice-cancel" type="button">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg>
          취소 후 돌아가기
        </button>
      </div>
    </div>`);
  voiceSession = {phase:'idle', stream:null, recorder:null, chunks:[], timer:null,
    user:authenticatedUser?.id, fridge:activeFridge, version:conversationVersion,
    status:$('#voice-status'), start:$('#voice-start'), stop:$('#voice-stop'),
    time:$('#voice-time'), progress:$('#voice-progress')};
  $('#voice-start').addEventListener('click', startVoiceCapture);
  $('#voice-stop').addEventListener('click', finishVoiceCapture);
  $('#voice-cancel').addEventListener('click', () => navigate(voiceReturnRoute));
}

function voiceIsCurrent(session) {
  return voiceSession === session && session.user === authenticatedUser?.id &&
    session.fridge === activeFridge && session.version === conversationVersion;
}

function updateVoiceProgress(session, elapsed) {
  const seconds = Math.min(elapsed, voiceLimit);
  session.progress.value = seconds;
  session.time.textContent = Math.floor(seconds) + '초';
}

function voiceFailure(session, message) {
  if (!voiceIsCurrent(session)) return;
  session.phase = 'idle';
  if (session.recorder?.state === 'recording') session.recorder.stop();
  releaseVoiceMedia(session);
  session.chunks = [];
  session.status.textContent = message;
  session.start.disabled = false;
  session.stop.disabled = true;
  updateVoiceProgress(session, 0);
  session.status.removeAttribute('aria-busy');
}

async function startVoiceCapture() {
  const session = voiceSession;
  if (!session || session.phase !== 'idle') return;
  if (!isSecureContext || !navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
    voiceFailure(session, '이 환경에서는 녹음할 수 없어요. HTTPS 또는 localhost에서 지원 브라우저로 접속해 주세요.'); return;
  }
  const mime = ['audio/webm;codecs=opus','audio/mp4','audio/ogg;codecs=opus','audio/webm']
    .find(type => MediaRecorder.isTypeSupported(type));
  if (!mime) { voiceFailure(session, '이 브라우저의 녹음 형식을 지원하지 않아요. 다른 브라우저에서 다시 시도해 주세요.'); return; }
  session.phase = 'opening';
  session.start.disabled = true;
  session.status.textContent = '마이크 권한을 확인하고 있어요…';
  try {
    const stream = await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true},video:false});
    if (!voiceIsCurrent(session)) { stream.getTracks().forEach(track => track.stop()); return; }
    session.stream = stream;
    session.recorder = new MediaRecorder(stream, {mimeType:mime});
    session.chunks = [];
    session.bytes = 0;
    session.recorder.ondataavailable = event => {
      if (!voiceIsCurrent(session) || !['recording','stopping'].includes(session.phase)) return;
      session.bytes += event.data.size;
      if (session.bytes > 4 * 1024 * 1024) { voiceFailure(session, '녹음 파일이 너무 커요. 질문을 짧게 다시 녹음해 주세요.'); return; }
      if (event.data.size) session.chunks.push(event.data);
    };
    session.recorder.onerror = () => voiceFailure(session, '녹음이 중단됐어요. 마이크 연결을 확인하고 다시 녹음해 주세요.');
    session.recorder.onstop = () => {
      if (voiceIsCurrent(session) && session.phase === 'stopping') transcribeVoice(session);
    };
    stream.getAudioTracks().forEach(track => track.addEventListener('ended', () => {
      if (session.phase === 'recording') voiceFailure(session, '마이크 연결이 끊어졌어요. 다시 연결한 뒤 녹음해 주세요.');
    }));
    session.recorder.start(250);
    session.phase = 'recording';
    session.started = performance.now();
    updateVoiceProgress(session, 0);
    session.stop.disabled = false;
    session.status.textContent = '녹음 중 · 질문을 말해 주세요.';
    session.stop.focus();
    session.timer = setInterval(() => {
      const elapsed = (performance.now() - session.started) / 1000;
      updateVoiceProgress(session, elapsed);
      if (elapsed >= voiceLimit) finishVoiceCapture();
    }, 200);
  } catch (error) {
    voiceFailure(session, error.name === 'NotAllowedError' ? '마이크 권한이 필요해요. 브라우저에서 허용한 뒤 다시 녹음해 주세요.' :
      error.name === 'NotFoundError' ? '마이크를 찾을 수 없어요. 연결한 뒤 다시 녹음해 주세요.' : '마이크를 시작하지 못했어요. 다른 앱의 사용 여부를 확인하고 다시 시도해 주세요.');
  }
}

function finishVoiceCapture() {
  const session = voiceSession;
  if (!session || session.phase !== 'recording') return;
  session.phase = 'stopping';
  session.stop.disabled = true;
  session.recorder.stop();
  releaseVoiceMedia(session);
}

async function transcribeVoice(session) {
  session.phase = 'transcribing';
  session.status.textContent = '질문을 글자로 바꾸고 있어요… 잠시만 기다려 주세요.';
  session.status.setAttribute('aria-busy', 'true');
  try {
    const blob = new Blob(session.chunks, {type:session.recorder.mimeType});
    session.chunks = [];
    if (!blob.size) throw new Error('녹음된 소리가 없어요. 다시 녹음해 주세요.');
    const data = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result.split(',')[1]);
      reader.onerror = () => reject(new Error('녹음을 읽지 못했어요. 다시 녹음해 주세요.'));
      reader.readAsDataURL(blob);
    });
    if (!voiceIsCurrent(session)) return;
    const result = await api('/api/speech/transcribe', 'POST', {mime:blob.type, data});
    if (!voiceIsCurrent(session)) return;
    const draft = [question.value.trim(), result.text.trim()].filter(Boolean).join(' ');
    if (draft.length > question.maxLength) throw new Error('기존 입력과 합친 질문이 500자를 넘어요. 취소하고 기존 입력을 줄인 뒤 다시 녹음해 주세요.');
    navigate(voiceReturnRoute);
    question.value = draft;
    if (typeof postUnifiedChatState === 'function') postUnifiedChatState();
    question.focus();
    question.setSelectionRange(draft.length, draft.length);
    notify('질문을 확인하고 수정한 뒤 보내기를 눌러 주세요.');
  } catch (error) { voiceFailure(session, error.message); }
}

addEventListener('pagehide', stopVoiceCapture);
