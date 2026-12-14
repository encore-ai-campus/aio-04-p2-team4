"use strict";

let saveState;
let shortcutSnapshot = '';
let shortcutQueue = Promise.resolve();

saveState = function() {
  refreshHome();
  if (!authenticatedUser || !state.shortcutSlots) return;
  const value = JSON.stringify(state.shortcutSlots);
  if (value === shortcutSnapshot) return;
  shortcutSnapshot = value;
  const slots = [...state.shortcutSlots];
  const userId = authenticatedUser.id;
  shortcutQueue = shortcutQueue.catch(() => {}).then(() => authenticatedUser?.id === userId ? api('/api/me/shortcuts','PUT',{slots}) : undefined).catch(async error => {
    notify(error.message);
    await loadState();
    if (location.hash === '#shortcuts') showShortcutSettings();
    else renderShortcuts();
  });
};
