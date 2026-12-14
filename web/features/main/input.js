"use strict";

let showImageInput;

function validateImageFile(file) {
  if (!file) throw new Error('이미지를 선택해 주세요.');
  if (file.size > 8*1024*1024) throw new Error('8MB 이하의 이미지를 선택해 주세요.');
  if (!['image/png','image/jpeg','image/webp'].includes(file.type)) throw new Error('PNG·JPEG·WebP 이미지를 선택해 주세요.');
}

async function uploadFile(file) {
  validateImageFile(file);
  const data = await new Promise((resolve,reject) => { const reader = new FileReader(); reader.onload = () => resolve(reader.result); reader.onerror = () => reject(new Error('이미지를 읽을 수 없습니다.')); reader.readAsDataURL(file); });
  return api('/api/uploads','POST',{data});
}

showImageInput = function(route) {
  if (route === 'camera') { showCameraInput(); return; }
  // 기능은 메인 그대로(자동 구분 analyzePhotoFile), 화면은 영수증 확인 화면 디자인(점선 카드·안내 문구). 고르면 바로 인식
  showPanel('이미지 첨부','<div class="rcpt rcpt-center"><p class="detail">식재료·영수증·제품 라벨 사진을 골라 주세요. 종류를 자동으로 구분해 인식해요.</p>' +
    '<form id="service-image"><label class="rcpt-upload">' +
    '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5h16v14H4zM4 15l4-4 4 4 3-3 5 5M15.5 9.5a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3z"/></svg>' +
    '<strong>사진 고르기</strong><span>JPG·PNG·WEBP, 8MB 이하</span>' +
    '<input class="sr-only" type="file" name="photo" id="image-input" accept="image/jpeg,image/png,image/webp"></label>' +
    '<img id="image-preview" class="image-preview" alt="선택한 사진 미리 보기" hidden>' + statusLine + '</form>' +
    '<p class="rcpt-fine">사진은 AI로 보내 종류를 구분하고, 영수증·라벨이면 상품·수량·금액도 읽어요.</p>' +
    RECEIPT_PRIVACY + '</div>');
  const form = $('#service-image');
  $('#image-input').addEventListener('change', async event => {
    const file = event.target.files[0];
    const status = form.querySelector('.status');
    status.textContent = '';
    if (!file) return;
    try {
      validateImageFile(file);
      event.target.disabled = true;
      status.textContent = '사진 종류를 구분하고 있어요…';
      await analyzePhotoFile(file,{source:'attachment'});
    } catch (error) {
      if (form.isConnected) { status.textContent = error.message; notify(error.message); }
    } finally {
      if (form.isConnected) { event.target.disabled = false; event.target.value = ''; }
    }
  });
};

// Saved-image selection; camera capture starts recognition directly.
function bindImageSubmission(form, getFile) {
  form.addEventListener('submit',event => {
    event.preventDefault(); busy(form.querySelector('[type=submit]'),async () => {
      const file = getFile();
      if (!file) throw new Error('이미지를 선택하거나 촬영해 주세요.');
      await analyzePhotoFile(file,{source:'attachment'});
    });
  });
}
