"use strict";

const workspacePicker = mountAimealWorkspacePicker($('#workspace-bar'));

function renderAccountLabel() {
  const button = $('#account');
  const label = authenticatedUser ? (authenticatedUser.name || state.profile || '로그인') : '로그인';
  button.textContent = label;
  button.title = label;
}

function refreshHome() {
  document.documentElement.toggleAttribute('data-authenticated',Boolean(state.profile));
  renderAccountLabel();
  renderInvitationNotification();
}
function renderWorkspace() {
  renderInvitationNotification();
  if (!authenticatedUser) {
    workspacePicker.hide();
    return;
  }
  workspacePicker.render(fridgeList, fridgeList.find(item => item.id === activeFridge));
}

workspacePicker.select.addEventListener('change', event => busy(event.target, async () => {
  workspacePicker.status.textContent = '';
  const nextFridge = entityId(event.target.value);
  let nextState;
  try {
    nextState = await api('/api/fridges/' + nextFridge + '/state?month=' + selectedMonth);
    await api('/api/active-fridge','POST',{fridge_id:nextFridge});
  } catch (error) {
    if (event.target.isConnected) event.target.value = String(activeFridge);
    throw error;
  }
  activeFridge = nextFridge;
  sessionStorage.setItem('aimeal-fridge', nextFridge);
  mutationKeys.clear();
  applyState(nextState);
  resetConversation();
  renderRoute(false);
  await loadConversation();
  workspacePicker.close();
}));

