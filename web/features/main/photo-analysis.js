"use strict";

let photoAnalysisSession = null;

function stopPhotoAnalysis() {
  if (photoAnalysisSession?.objectUrl) URL.revokeObjectURL(photoAnalysisSession.objectUrl);
  photoAnalysisSession = null;
}

function currentPhotoAnalysis(session) {
  return photoAnalysisSession === session && session.root.isConnected &&
    session.user === authenticatedUser?.id && session.fridge === activeFridge;
}

function showPhotoAnalysis() {
  // 기능은 메인 그대로, 화면은 영수증 화면과 같은 로딩 카드(가운데 정렬, 단계·지난 초). 사진 미리보기는 쓰지 않음
  showPanel('사진 인식','<div class="rcpt"><p class="detail rcpt-center" id="photo-analysis-guide">사진 종류를 자동으로 구분해 인식해요. 결과를 확인하고 수정한 뒤 등록해 주세요.</p>' +
    '<div class="rcpt-analyze" id="photo-analysis"><img id="auto-photo-preview" alt="" hidden>' +
    '<p class="status" id="auto-photo-status" role="status">인식할 사진이 없어요. 사진을 촬영하거나 첨부해 주세요.</p></div>' +
    '<div class="rcpt-actions" id="auto-photo-actions"><button class="button-text rcpt-secondary" id="auto-photo-back" type="button">다시 촬영</button>' +
    '<button class="button-text rcpt-secondary" id="auto-photo-retry" type="button" hidden>다시 인식</button>' +
    '<button class="button-text rcpt-secondary" id="auto-photo-manual" type="button" hidden>품목 직접 입력</button></div></div>');
  const session={root:$('#photo-analysis'),user:authenticatedUser?.id,fridge:activeFridge,file:null,upload:null,source:'camera',pending:false,objectUrl:null};
  photoAnalysisSession=session;
  $('#auto-photo-back').addEventListener('click',()=>openPanel(session.source==='attachment'?'attachment':'camera'));
  $('#auto-photo-retry').addEventListener('click',()=>runPhotoAnalysis(session));
  $('#auto-photo-manual').addEventListener('click',()=>presentPhotoResult({type:'unknown',items:[],engine:'manual',automatic:true,
    message:'자동 인식을 완료하지 못했어요. 사진을 확인하고 품목·수량을 직접 입력해 주세요.'},session));
}

async function analyzePhotoFile(file,{source='camera',upload=null}={}) {
  validateImageFile(file);
  if (location.hash==='#photo-analysis') renderRoute(false);
  else navigate('photo-analysis');
  const session=photoAnalysisSession;
  if (!session) return;
  session.file=file; session.source=source; session.upload=upload;
  $('#auto-photo-back').textContent=source==='attachment'?'다른 사진 선택':'다시 촬영';
  const preview=$('#auto-photo-preview');
  if (upload) preview.src=upload.url;
  else { session.objectUrl=URL.createObjectURL(file); preview.src=session.objectUrl; }
  await runPhotoAnalysis(session);
}

async function runPhotoAnalysis(session) {
  if (!currentPhotoAnalysis(session) || !session.file || session.pending) return;
  session.pending=true;
  const status=$('#auto-photo-status');
  $('#auto-photo-retry').hidden=true; $('#auto-photo-manual').hidden=true;
  status.setAttribute('aria-busy','true');
  const started=Date.now();
  try {
    if (!session.upload) {
      status.textContent='사진을 업로드하고 있어요…';
      showLoadingCard(session.root, PHOTO_STEPS, 0, started);
      const upload=await uploadFile(session.file);
      if (!currentPhotoAnalysis(session)) return;
      session.upload=upload;
      if (session.objectUrl) { URL.revokeObjectURL(session.objectUrl); session.objectUrl=null; }
      $('#auto-photo-preview').src=upload.url;
    }
    status.textContent='사진 종류를 자동으로 구분하고 인식하고 있어요…';
    showLoadingCard(session.root, PHOTO_STEPS, 1, started);
    const result=await api('/api/uploads/'+session.upload.id+'/analyze','POST',{});
    if (!currentPhotoAnalysis(session)) return;
    await presentPhotoResult(result,session,started);
  } catch (error) {
    if (currentPhotoAnalysis(session)) {
      removeLoadingCard(session.root);
      status.textContent=error.message+' 다시 인식하거나 품목을 직접 입력할 수 있어요.';
      $('#auto-photo-retry').hidden=false; $('#auto-photo-manual').hidden=false;
    }
  } finally {
    if (currentPhotoAnalysis(session)) { session.pending=false; status.removeAttribute('aria-busy'); }
  }
}

function presentPhotoResult(result,session,started) {
  if (!currentPhotoAnalysis(session)) return;
  if (result.type==='receipt' || result.type==='label') return showAutoReceiptResult(result,session,started);
  const photo={file:session.file,upload:session.upload,source:session.source};
  navigate('ingredients'); showAutoIngredientResult(result,photo);
}
