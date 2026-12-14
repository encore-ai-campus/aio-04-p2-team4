"use strict";

// Read-only snapshots refresh the bell without replacing an in-progress form.
let notificationSnapshot = null;

function notificationContext() {
  const user = authenticatedUser?.id;
  const cached = notificationSnapshot;
  const inventory = cached && cached.user === user && cached.fridge === activeFridge &&
    cached.localInventory === state.inventory ? cached.items : state.inventory;
  return {
    user, fridge:activeFridge, inventory, invitations,
    name:fridgeList.find(item => item.id === activeFridge)?.name
  };
}

async function refreshInvitationNotifications() {
  const user = authenticatedUser?.id, fridge = activeFridge, localInventory = state.inventory;
  if (!user || !fridge) return false;
  const [received,latest] = await Promise.all([
    api('/api/invitations'),api('/api/fridges/' + fridge + '/state?month=' + selectedMonth)
  ]);
  if (authenticatedUser?.id !== user || activeFridge !== fridge) return false;
  invitations = received.items;
  // A local mutation that completed during this request takes precedence.
  if (state.inventory === localInventory) notificationSnapshot = {user,fridge,localInventory,items:latest.inventory};
  renderInvitationNotification();
  return true;
}

const homeNotifications = mountNotificationCenter({
  anchor:$('#account'),
  context:notificationContext,
  refresh:refreshInvitationNotifications,
  markRead:(fridge, keys) => api('/api/fridges/' + fridge + '/notifications/read','POST',{keys}),
  async openIngredient(id, fridge, current) {
    const latest = await api('/api/fridges/' + fridge + '/state?month=' + selectedMonth);
    if (!current()) return;
    applyState(latest);
    if (!state.inventory.some(item => String(item.id) === id && item.amount > 0)) return false;
    homeNotifications.close(false);
    openTeamFeature('fridge',{fridgeId:fridge,ingredientId:entityId(id)});
  },
  reportError:notify
});

function renderInvitationNotification() {
  homeNotifications.render();
}

setInterval(() => {
  if (authenticatedUser && !document.hidden) refreshInvitationNotifications().catch(() => {});
},30000);
