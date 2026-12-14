"use strict";

// Shared rendering primitives from the original Aimeal demo. Domain operations
// live in feature modules and team integration callbacks; styles stay intact.
const recipes = [];
let state = {profile:'', inventory:[], shopping:[], timeline:[], consumptions:[], members:[], budget:0};
const $ = selector => document.querySelector(selector);
const form = $('#ask');
const question = $('#question');
const featurePage = $('#panel');
const panelBody = $('#panel-body');
const money = new Intl.NumberFormat('ko-KR');
const won = amount => money.format(amount) + '원';
const amountLabel = (amount,unit) => amount == null ? '수량 미등록' : String(Math.round(amount*1000)/1000) + (unit || '');
const entityId = value => /^\d+$/.test(String(value)) ? Number(value) : String(value);
const messageTime = new Intl.DateTimeFormat('ko-KR',{dateStyle:'short',timeStyle:'short',timeZone:'Asia/Seoul'});
const escapeText = value => String(value).replace(/[&<>"']/g,char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
const statusLine = '<p class="status" role="status"></p>';
const receiptUnits = ['개','모','팩','단','병','통','봉지','상자','캔','g','mL'];
const foodGroups = {produce:['채소·과일'],meat:['육류'],seafood:['수산물'],dairy:['유제품·달걀'],pantry:['가공식품·공산품'],other:['기타']};
let showLogin, showMyPage, showSharingSettings, showFridge, showShopping,
    showBudget, showRecommendations,
    showSharing, showMemberProfile, showInviteForm, showInvitePreview,
    showRecipe;

function rows(items) {
  return '<div class="panel-list">' + items.map(([name,value]) => '<div class="panel-row"><strong>' + escapeText(name) + '</strong><span class="detail">' + escapeText(value) + '</span></div>').join('') + '</div>';
}
function showPanel(title,markup) {
  $('#panel-heading').textContent = title;
  panelBody.innerHTML = markup;
}
function showAccount() { if (state.profile) showMyPage(); else showLogin(); }
function renderFeature(name) {
  const renderers = {share:showSharing,'sharing-settings':showSharingSettings,fridge:showFridge,shopping:showShopping,budget:showBudget,account:showAccount,timeline:showActivityTimeline,recipes:showRecommendations};
  if (name === 'menu') showPanel('전체 메뉴',$('#menu-template').innerHTML);
  else renderers[name]?.();
}
let sharingDialogReturnFocus;
function closeSharingDialog(restoreFocus = true) {
  const dialog = $('#sharing-dialog');
  if (!dialog) return;
  dialog.close(); dialog.remove();
  if (restoreFocus && sharingDialogReturnFocus?.isConnected) sharingDialogReturnFocus.focus();
}
function sharingDialog(title,content,confirmLabel,onConfirm,returnFocus) {
  const previous = returnFocus || document.activeElement;
  closeSharingDialog(false); sharingDialogReturnFocus = previous;
  const dialog = document.createElement('dialog');
  dialog.id = 'sharing-dialog'; dialog.className = 'sharing-dialog'; dialog.setAttribute('aria-labelledby','sharing-dialog-title');
  dialog.innerHTML = '<h2 id="sharing-dialog-title">' + escapeText(title) + '</h2>' + content + statusLine + '<div class="sharing-actions"><button type="button" class="button-text" data-sharing-cancel>닫기</button><button type="button" class="primary" data-sharing-confirm>' + escapeText(confirmLabel) + '</button></div>';
  dialog.querySelector('[data-sharing-cancel]').addEventListener('click',() => closeSharingDialog());
  dialog.querySelector('[data-sharing-confirm]').addEventListener('click',() => onConfirm(dialog));
  dialog.addEventListener('cancel',event => { event.preventDefault(); closeSharingDialog(); });
  dialog.addEventListener('submit',event => {
    if (event.defaultPrevented) return;
    event.preventDefault(); dialog.querySelector('[data-sharing-confirm]').click();
  });
  document.body.append(dialog); dialog.showModal();
}
addEventListener('popstate',() => closeSharingDialog(false));

document.addEventListener('click', event => {
  const button = event.target.closest('button');
  if (button?.dataset.recipe) showRecipe({id:button.dataset.recipe});
  if (button?.dataset.memberProfile) navigate('member/' + button.dataset.memberProfile);
});
