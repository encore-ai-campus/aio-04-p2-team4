"use strict";

let ingredientPhotoSession = null;

function stopIngredientReview() {
  if (ingredientPhotoSession?.objectUrl) URL.revokeObjectURL(ingredientPhotoSession.objectUrl);
  ingredientPhotoSession = null;
}

function currentIngredientReview(session) {
  return ingredientPhotoSession === session && session.root.isConnected &&
    session.user === authenticatedUser?.id && session.fridge === activeFridge;
}

function showIngredientReview() {
  showPanel('식재료 확인', '<p class="detail">사진에서 찾은 품목·수량을 확인하고 수정한 뒤 등록해 주세요.</p>' +
    '<div class="panel-form" id="ingredient-photo"><img class="image-preview" id="ingredient-photo-preview" alt="분석할 식재료 사진" hidden>' +
    '<p class="status" id="ingredient-photo-status" role="status">분석할 사진이 없어요. 사진을 촬영하거나 품목을 직접 추가해 주세요.</p></div>' +
    '<div class="service-actions"><button class="button-text" type="button" id="ingredient-retake">다시 촬영</button>' +
    '<button class="button-text" type="button" id="ingredient-recognize-retry" hidden>다시 인식</button></div>' +
    '<p class="service-note">AI 인식 결과는 후보예요. 가려진 개수·무게는 확정할 수 없으니 수량을 확인해 주세요. 가격·소비기한은 자동으로 추정하지 않아요.</p><div id="ingredient-editor"></div>');
  ingredientPhotoSession = {root:$('#ingredient-photo'),user:authenticatedUser?.id,fridge:activeFridge,uploadId:'',pending:false,key:crypto.randomUUID(),objectUrl:null};
  $('#ingredient-retake').addEventListener('click', () => {
    if (ingredientPhotoSession?.source === 'attachment') openPanel('attachment');
    else openPanel('camera');
  });
  const session = ingredientPhotoSession;
  $('#ingredient-recognize-retry').addEventListener('click', () => {
    if (session.automaticPhoto) analyzePhotoFile(session.automaticPhoto.file,{source:session.source,upload:session.automaticPhoto.upload});
    else analyzeIngredientPhoto(session);
  });
  renderIngredientEditor([]);
}

function showAutoIngredientResult(result,photo) {
  const session=ingredientPhotoSession;
  if (!session) return;
  session.automaticPhoto=photo; session.file=photo.file; session.source=photo.source;
  session.uploadId=photo.upload?.id || '';
  $('#panel-heading').textContent=result.type==='unknown'?'품목 확인':'식재료 확인';
  $('#ingredient-retake').textContent=photo.source==='attachment'?'다른 사진 선택':'다시 촬영';
  $('#ingredient-recognize-retry').hidden=false;
  const preview=$('#ingredient-photo-preview');
  if (photo.upload) preview.src=photo.upload.url;
  else if (photo.file) { session.objectUrl=URL.createObjectURL(photo.file); preview.src=session.objectUrl; }
  preview.hidden=!preview.getAttribute('src');
  renderIngredientEditor(result.items || []);
  $('#ingredient-photo-status').textContent=(result.message || '사진을 확인하고 품목·수량을 수정해 주세요.') + (result.classificationNote ? ' '+result.classificationNote : '');
}

async function recognizeIngredientPhoto(file, {source='camera'} = {}) {
  const session = ingredientPhotoSession;
  if (!session) return;
  session.source = source;
  $('#ingredient-retake').textContent = source === 'attachment' ? '다른 사진 선택' : '다시 촬영';
  session.file = file;
  session.objectUrl = URL.createObjectURL(file);
  $('#ingredient-photo-preview').src = session.objectUrl;
  $('#ingredient-photo-preview').hidden = false;
  await analyzeIngredientPhoto(session);
}

async function analyzeIngredientPhoto(session) {
  if (!currentIngredientReview(session) || session.pending) return;
  session.pending = true;
  renderIngredientEditor([]);
  const controls = [...$('#ingredient-items').querySelectorAll('input,select,button')];
  controls.forEach(control => control.disabled = true);
  const status = $('#ingredient-photo-status');
  const retry = $('#ingredient-recognize-retry');
  retry.hidden = true;
  status.setAttribute('aria-busy','true');
  try {
    if (!session.uploadId) {
      status.textContent = '사진을 업로드하고 있어요…';
      const uploaded = await uploadFile(session.file);
      if (!currentIngredientReview(session)) return;
      session.uploadId = uploaded.id;
      if (session.objectUrl) { URL.revokeObjectURL(session.objectUrl); session.objectUrl = null; }
      $('#ingredient-photo-preview').src = uploaded.url;
    }
    status.textContent = 'AI가 식재료와 수량을 확인하고 있어요…';
    const result = await api('/api/uploads/'+session.uploadId+'/ingredients','POST',{});
    if (!currentIngredientReview(session)) return;
    renderIngredientEditor(result.items);
    status.textContent = result.message;
    $('#ingredient-items [name=name]')?.focus({preventScroll:true});
  } catch (error) {
    if (currentIngredientReview(session)) {
      status.textContent = error.message + ' 다시 인식하거나 품목을 직접 입력할 수 있어요.';
      retry.hidden = false;
    }
  } finally {
    if (currentIngredientReview(session)) {
      session.pending = false;
      status.removeAttribute('aria-busy');
      controls.forEach(control => { if (control.isConnected) control.disabled = false; });
    }
  }
}

function renderIngredientEditor(items) {
  const session = ingredientPhotoSession;
  $('#ingredient-editor').innerHTML = '<form class="panel-form" id="ingredient-items"><div id="ingredient-item-rows"></div>' +
    '<button type="button" class="button-text" id="ingredient-add">품목 추가</button><button type="submit" class="primary">확인한 재료 등록</button>' + statusLine + '</form>';
  const form = $('#ingredient-items');
  const add = item => {
    const row = document.createElement('div'); row.className='receipt-edit';
    row.innerHTML = field('name','품목',item.name || '', 'required maxlength="40"') +
      field('amount','수량',item.amount ?? '', 'type="number" min="0.001" max="999999" step="0.001" required placeholder="확인"') +
      '<label>단위<select name="unit">' + unitOptions(item.unit || '개') + '</select></label>' +
      '<button type="button" class="button-text" aria-label="품목 제외">제외</button><div class="expiry-field">' + field('expiry','소비기한 (선택)','','type="date"') + '</div>' +
      ((item.uncertain || item.amount == null) ? '<p class="service-note ingredient-item-note">' + escapeText(item.note || '수량이나 품목이 불확실해요. 직접 확인하고 수정해 주세요.') + '</p>' : '');
    row.querySelector('button').addEventListener('click',()=>row.remove());
    $('#ingredient-item-rows').append(row);
  };
  items.forEach(add); if (!items.length) add({});
  $('#ingredient-add').addEventListener('click',()=>{add({}); $('#ingredient-item-rows .receipt-edit:last-child [name=name]').focus();});
  form.addEventListener('submit',event=>{
    event.preventDefault();
    busy(form.querySelector('[type=submit]'),async()=>{
      if (!currentIngredientReview(session) || session.pending) return;
      const items=[...form.querySelectorAll('.receipt-edit')].map(row=>({name:row.querySelector('[name=name]').value,
        amount:Number(row.querySelector('[name=amount]').value),unit:row.querySelector('[name=unit]').value,expiry:row.querySelector('[name=expiry]').value}));
      if (!items.length) throw new Error('등록할 품목을 추가해 주세요.');
      const controls=[...form.querySelectorAll('input,select,button')]; controls.forEach(control=>control.disabled=true);
      try {
        await api('/api/fridges/'+session.fridge+'/ingredients/import','POST',{items,uploadId:session.uploadId},session.key);
      } finally {
        if (currentIngredientReview(session)) controls.forEach(control=>control.disabled=false);
      }
      if (!currentIngredientReview(session)) return;
      await loadState();
      if (!currentIngredientReview(session)) return;
      navigate('fridge'); notify('확인한 식재료를 냉장고에 등록했어요.');
    });
  });
}
