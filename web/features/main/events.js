"use strict";

// Main-page entry points only. Other domain screens are delegated to the team integration callback.
$('#open-menu').addEventListener('click', () => openPanel('menu'));
$('#account').addEventListener('click', () => openPanel('account'));
document.addEventListener('click', event => {
  const button = event.target.closest('button');
  if (button?.dataset.panel) openPanel(button.dataset.panel);
});
document.addEventListener('submit', event => {
  if (event.target !== form) return;
  event.preventDefault();
  event.stopImmediatePropagation();
  submitQuery(question.value);
}, true);
