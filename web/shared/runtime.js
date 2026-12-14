"use strict";

let csrfToken = '';
let activeFridge = null;
let fridgeList = [];
let invitations = [];
let authenticatedUser = null;
let selectedMonth = new Date().toLocaleDateString('sv-SE', {timeZone:'Asia/Seoul'}).slice(0, 7);
let statusTimer;
const mutationKeys = new Map();
const originalRenderRoute = renderRoute;
const todayInput = () => new Date().toLocaleDateString('sv-SE', {timeZone:'Asia/Seoul'});
const fpath = path => '/api/fridges/' + activeFridge + '/' + path;
const keyFor = name => {
  if (!mutationKeys.has(name)) mutationKeys.set(name, crypto.randomUUID());
  return mutationKeys.get(name);
};
const field = (name, title, value = '', extra = '') => '<label>' + title + '<input name="' + name + '" value="' + escapeText(value ?? '') + '" ' + extra + '></label>';
const unitOptions = selected => receiptUnits.map(unit => '<option' + (unit === selected ? ' selected' : '') + '>' + unit + '</option>').join('');

function notify(message) {
  $('#service-status').textContent = message;
  clearTimeout(statusTimer);
  statusTimer = setTimeout(() => { $('#service-status').textContent = ''; }, 6500);
}

async function api(path, method = 'GET', body, key) {
  path = featureApiPath(path);
  const headers = featureAuthHeaders();
  if (method !== 'GET') {
    headers['Content-Type'] = 'application/json';
    headers['X-CSRF-Token'] = csrfToken;
  }
  if (key) headers['Idempotency-Key'] = key;
  let response;
  try {
    response = await fetch(path, {method, headers, credentials:'same-origin', body:body === undefined ? undefined : JSON.stringify(body)});
  } catch {
    throw new Error('서버에 연결할 수 없습니다. 서버 실행 상태를 확인하고 다시 시도해 주세요.');
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw apiResponseError(response.status,data,path);
  return data;
}

function apiResponseError(status,data,path) {
    if (status === 401 && !path.includes('/auth/')) {
      authenticatedUser = null;
      csrfToken = '';
      resetConversation();
      state.profile = '';
      refreshHome();
      workspacePicker.hide();
      navigate('account');
      showLogin();
    }
    return new Error(data.error?.message || (typeof data.detail === 'string' ? data.detail : '요청에 실패했습니다. 다시 시도해 주세요.'));
}

async function busy(element, task) {
  if (element?.getAttribute('aria-busy') === 'true') return;
  if (element) { element.setAttribute('aria-busy','true'); element.disabled = true; }
  try { return await task(); }
  catch (error) {
    const scope = element?.closest('form, dialog');
    const status = scope?.querySelector('.status');
    if (status) status.textContent = error.message;
    notify(error.message);
  } finally {
    if (element?.isConnected) { element.removeAttribute('aria-busy'); element.disabled = false; }
  }
}

async function loadState() {
  const fridge = activeFridge;
  const data = await api('/api/fridges/' + fridge + '/state?month=' + selectedMonth);
  if (fridge !== activeFridge) return;
  applyState(data);
}

function applyState(data) {
  state = data;
  recipes.splice(0, recipes.length, ...data.catalog);
  state.person = {email:'',birth:'',constitution:'',height:'',weight:'',...state.person};
  shortcutSnapshot = JSON.stringify(state.shortcutSlots);
  refreshHome();
  renderWorkspace();
}

renderRoute = function(animate = true) {
  const route = location.hash.slice(1);
  if (!authenticatedUser && route && route !== 'home' && route !== 'account' && route !== 'menu') {
    history.replaceState(null,'','#account');
  }
  originalRenderRoute(animate);
};
window.addEventListener('pageshow',event=>{
  if (event.persisted && authenticatedUser && activeFridge) {
    loadState().then(()=>renderRoute(false)).catch(error=>notify(error.message));
  }
});

function confirmAction(title, message, label, task) {
  sharingDialog(title,'<p>' + escapeText(message) + '</p>',label,dialog => busy(dialog.querySelector('[data-sharing-confirm]'),async () => { await task(); closeSharingDialog(false); }));
}
