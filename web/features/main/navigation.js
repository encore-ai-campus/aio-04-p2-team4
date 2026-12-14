"use strict";

const home = $("#home");
const shortcuts = $("#shortcuts");
const tools = $(".tools");
// 냉장고 구성원(share)은 바로가기에서 뺌 (2026-12-11) — 저장된 설정에 남아 있어도 화면에는 안 보임
const choices = {
  budget: aimealMenu.budget,
  fridge: aimealMenu.fridge,
  shopping: aimealMenu.shopping,
  recipes: aimealMenu.recipes,
  timeline: aimealMenu.timeline
};
const preferredSlots = [2, 3, 1, 4, 0];
const icon = aimealMenuIcon;
const menuTemplate = $("#menu-template");
const menuTrigger = $("#open-menu");
const menuPreview = $("#menu-preview");
const floatingMenu = $("#floating-menu");
prepareAimealMenu(menuTemplate);
menuPreview.append(menuTemplate.content.cloneNode(true));
menuPreview.querySelectorAll(".menu-list button > span").forEach(description => description.remove());

function showMenuPreview(open) {
  menuPreview.hidden = !open;
  menuTrigger.setAttribute("aria-expanded", String(open));
}

floatingMenu.addEventListener("pointerenter", event => {
  if (event.pointerType === "mouse" && location.hash !== "#menu") showMenuPreview(true);
});
floatingMenu.addEventListener("pointerleave", () => {
  if (!menuPreview.contains(document.activeElement)) showMenuPreview(false);
});
floatingMenu.addEventListener("focusout", event => {
  if (!floatingMenu.contains(event.relatedTarget) && !floatingMenu.matches(":hover")) showMenuPreview(false);
});
menuTrigger.addEventListener("keydown", event => {
  if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
  event.preventDefault();
  showMenuPreview(true);
  menuPreview.querySelector("button").focus();
});

function shortcutPositions() {
  const positions = Array(preferredSlots.length).fill(null);
  const saved = state.shortcutSlots;
  if (Array.isArray(saved)) {
    saved.slice(0, positions.length).forEach((key, index) => {
      if (Object.hasOwn(choices, key) && !positions.includes(key)) positions[index] = key;
    });
    return positions;
  }
  const previous = Array.isArray(state.shortcuts) ? state.shortcuts : ["budget"];
  [...new Set(previous)].filter(key => Object.hasOwn(choices, key))
    .slice(0, positions.length).forEach((key, index) => {
      if (Object.hasOwn(aimealMenu, key)) positions[preferredSlots[index]] = key;
    });
  return positions;
}

function renderShortcuts(grid = shortcuts) {
  const positions = shortcutPositions();
  const editing = grid !== shortcuts;
  const addAt = preferredSlots.find(index => !positions[index]);
  if (!editing) $("#edit-shortcuts").hidden = addAt !== undefined;
  const items = positions.map((key, index) => {
    if (key) {
      const [label, path] = choices[key];
      return `<button type="button" class="quick-link" data-position="${index}" aria-keyshortcuts="Shift+ArrowLeft Shift+ArrowRight"
        ${editing ? "" : 'data-panel="' + key + '"'} style="--slot:${index + 1}">
        <span class="quick-icon">${icon(path)}</span>${label}</button>`;
    }
    if (editing) return `<span class="shortcut-empty" aria-hidden="true" style="--slot:${index + 1}"></span>`;
    if (index !== addAt) return "";
    return `<button type="button" class="quick-link add" data-panel="shortcuts" style="--slot:${index + 1}">
      <span class="quick-icon">${icon("M10.5 4h3v6.5H20v3h-6.5V20h-3v-6.5H4v-3h6.5Z")}</span>바로가기 추가</button>`;
  });
  grid.innerHTML = items.join("") + '<span class="shortcut-drop" aria-hidden="true" hidden></span>';
}

function moveShortcut(grid, from, to, restoreFocus) {
  if (from === to || to < 0 || to >= preferredSlots.length) return;
  const positions = shortcutPositions();
  if (!positions[from]) return;
  const label = choices[positions[from]][0];
  [positions[from], positions[to]] = [positions[to], positions[from]];
  state.shortcutSlots = positions;
  saveState();
  renderShortcuts(grid);
  if (restoreFocus) grid.querySelector(`[data-position="${to}"]`).focus();
  $("#shortcut-status").textContent = label + " 바로가기를 " + (to + 1) + "번 자리로 이동했어요.";
}

function enableShortcutReordering(grid) {
  let drag;
  let suppressClick = false;
  const positionAt = x => {
    const rect = grid.getBoundingClientRect();
    return Math.max(0, Math.min(preferredSlots.length - 1, Math.floor((x - rect.left) / (rect.width / preferredSlots.length))));
  };
  grid.addEventListener("pointerdown", event => {
    suppressClick = false;
    const button = event.target.closest("[data-position]");
    if (!button || !event.isPrimary || event.button !== 0) return;
    drag = { id: event.pointerId, button, from: Number(button.dataset.position), x: event.clientX, active: false };
    button.setPointerCapture(event.pointerId);
  });
  grid.addEventListener("pointermove", event => {
    if (drag?.id !== event.pointerId || (!drag.active && Math.abs(event.clientX - drag.x) < 8)) return;
    drag.active = true;
    drag.button.classList.add("is-dragging");
    const marker = grid.querySelector(".shortcut-drop");
    marker.style.setProperty("--slot", positionAt(event.clientX) + 1);
    marker.hidden = false;
  });
  function finishDrag(event) {
    if (drag?.id !== event.pointerId) return;
    const { button, from, active } = drag;
    drag = null;
    button.classList.remove("is-dragging");
    grid.querySelector(".shortcut-drop").hidden = true;
    if (!active || event.type !== "pointerup") return;
    suppressClick = true;
    const box = grid.getBoundingClientRect();
    if (event.clientX >= box.left && event.clientX <= box.right && event.clientY >= box.top && event.clientY <= box.bottom) {
      moveShortcut(grid, from, positionAt(event.clientX), false);
    }
  }
  ["pointerup", "pointercancel", "lostpointercapture"].forEach(type => grid.addEventListener(type, finishDrag));
  grid.addEventListener("click", event => {
    if (!suppressClick || !event.detail) return;
    event.preventDefault();
    event.stopPropagation();
  }, true);
  grid.addEventListener("keydown", event => {
    const button = event.target.closest("[data-position]");
    if (!button || !event.shiftKey || !["ArrowLeft", "ArrowRight"].includes(event.key)) return;
    event.preventDefault();
    const from = Number(button.dataset.position);
    moveShortcut(grid, from, from + (event.key === "ArrowLeft" ? -1 : 1), true);
  });
}

function showShortcutSettings() {
  const selected = shortcutPositions().filter(Boolean);
  showPanel("바로가기 설정", '<p class="detail shortcut-guide">' + selected.length + ' / 5개 사용 중</p>' +
    '<p class="detail shortcut-guide">아이콘을 옆자리로 드래그해 위치를 바꾸세요. 키보드로는 Shift와 방향키를 누르세요.</p>' +
    '<div class="quick-links shortcut-editor" id="shortcut-editor" role="group" aria-label="바로가기 위치 편집"></div>' +
    '<div id="shortcut-settings" class="menu-list">' +
    Object.entries(choices).filter(([key]) => Object.hasOwn(aimealMenu, key)).map(([key, [label]]) => {
      const active = selected.includes(key);
      return '<button type="button" data-shortcut="' + key + '"' +
        (!active && selected.length >= preferredSlots.length ? " disabled" : "") +
        "><strong>" + label + "</strong><span>" + (active ? "제거" : "추가") + "</span></button>";
    }).join("") + '</div><a class="primary shortcut-done" href="#home">완료</a>');
  const editor = $("#shortcut-editor");
  renderShortcuts(editor);
  enableShortcutReordering(editor);
}

const toggle = document.createElement("button");
toggle.type = "button";
toggle.className = "tool menu-toggle";
toggle.innerHTML = icon("M4 5h16v3H4zm0 5.5h16v3H4zM4 16h16v3H4z") + "도구";
toggle.setAttribute("aria-expanded", "false");
tools.id = "chat-tools";
toggle.setAttribute("aria-controls", tools.id);
tools.before(toggle);
function closeTools() {
  toggle.setAttribute("aria-expanded", "false");
  if (location.hash === "#chat") tools.hidden = true;
}
function setChatActive(active) {
  const inChat = location.hash === "#chat";
  home.classList.remove("chatting");
  toggle.hidden = !inChat;
  tools.classList.toggle("menu-popover", inChat);
  tools.hidden = inChat;
  toggle.setAttribute("aria-expanded", "false");
}
toggle.addEventListener("click", () => {
  tools.hidden = !tools.hidden;
  toggle.setAttribute("aria-expanded", String(!tools.hidden));
});
document.addEventListener("click", event => {
  if (!form.contains(event.target)) closeTools();
  if (!floatingMenu.contains(event.target)) showMenuPreview(false);
  const key = event.target.closest("[data-shortcut]")?.dataset.shortcut;
  if (key) {
    const positions = shortcutPositions();
    const current = positions.indexOf(key);
    const open = preferredSlots.find(index => !positions[index]);
    if (current >= 0) positions[current] = null;
    else if (open !== undefined) positions[open] = key;
    state.shortcutSlots = positions;
    saveState();
    showShortcutSettings();
    $("[data-shortcut='" + key + "']").focus({ preventScroll: true });
  }

});
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && !menuPreview.hidden) {
    const focusWasInside = menuPreview.contains(document.activeElement);
    showMenuPreview(false);
    if (focusWasInside) menuTrigger.focus();
    return;
  }
  if (event.key === "Escape" && location.hash === "#chat" && !tools.hidden) {
    closeTools();
    toggle.focus();
  }
});
setChatActive(false);
enableShortcutReordering(shortcuts);
// Render after shared/bootstrap.js has loaded the authenticated session.
