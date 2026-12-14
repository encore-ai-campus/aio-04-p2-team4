"use strict";

const home = $("#home");
const chat = $("#chat");
const chatHistory = $(".chat-history");
const shortcuts = $("#shortcuts");
const tools = $(".tools");
const choices = {
  budget: ["식비 가계부", "M6 2h12l2 2v16l-2 2H6l-2-2V4Zm2 5v2h8V7Zm0 4v2h8v-2Zm0 4v2h5v-2Z"],
  fridge: ["내 냉장고", "M7 2h10a3 3 0 0 1 3 3v5H4V5a3 3 0 0 1 3-3Zm8 3v3h2V5ZM4 12h16v7a3 3 0 0 1-3 3H7a3 3 0 0 1-3-3Zm11 2v4h2v-4Z"],
  shopping: ["장보기", "M2 3h4l1 4h15l-3 9H8L4 5H2Zm8 15a2 2 0 1 0 0 4 2 2 0 0 0 0-4Zm8 0a2 2 0 1 0 0 4 2 2 0 0 0 0-4Z"],
  recipes: ["레시피 찾기", "M10 2a8 8 0 0 1 6.5 12.7l5 5-2 2-5-5A8 8 0 1 1 10 2Zm0 3a5 5 0 1 0 0 10 5 5 0 0 0 0-10Z"],
  timeline: ["활동 기록", "M12 2a10 10 0 1 1 0 20 10 10 0 0 1 0-20Zm-1 4v7l5 3 1-2-4-2V6Z"],
  receipt: ["영수증 스캔", "M5 2h14v20l-3-2-4 2-4-2-3 2Zm3 5v2h8V7Zm0 4v2h8v-2Zm0 4v2h5v-2Z"],
  share: ["지인·가족 공유", "M18 2a4 4 0 0 0-3.8 5.3l-4.7 2.8a4 4 0 1 0 0 3.8l4.7 2.8A4 4 0 1 0 16 15l-5.5-3.2 5.5-3.3A4 4 0 1 0 18 2Z"]
};
const preferredSlots = [2, 3, 1, 4, 0];
const routeNames = new Set(["menu", ...Object.keys(choices), ...Object.keys(sharingRoutes), "account", "voice", "camera", "attachment", "shortcuts", "fridge/add"]);
const icon = path => '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path fill-rule="evenodd" d="' + path + '"/></svg>';
const extraIcons = {
  "fridge/add": "M11 4h2v7h7v2h-7v7h-2v-7H4v-2h7Z",
  menu: "M4 5h16v2.5H4zm0 5.75h16v2.5H4zM4 16.5h16V19H4z",
  account: "M12 2a5 5 0 1 1 0 10 5 5 0 0 1 0-10ZM3 21a9 9 0 0 1 18 0Z",
  shortcuts: "M4 4h7v7H4Zm9 0h7v7h-7ZM4 13h7v7H4Zm11 0h2v2h3v2h-3v3h-2v-3h-2v-2h2Z"
};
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

function animatePage(page) {
  page.getAnimations().forEach(animation => animation.cancel());
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  page.animate(
    [{ offset: 0, transform: "translateY(24px)", opacity: .82 }, { offset: 1, transform: "none", opacity: 1 }],
    { duration: 240, easing: "cubic-bezier(.23, 1, .32, 1)" }
  );
}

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
    .slice(0, positions.length).forEach((key, index) => { positions[preferredSlots[index]] = key; });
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
  showPanel("바로가기 설정", '<p class="detail">' + selected.length + ' / 5개 사용 중</p>' +
    '<p class="detail">아이콘을 옆자리로 드래그해 위치를 바꾸세요. 키보드로는 Shift와 방향키를 누르세요.</p>' +
    '<div class="quick-links shortcut-editor" id="shortcut-editor" role="group" aria-label="바로가기 위치 편집"></div>' +
    '<div id="shortcut-settings" class="menu-list">' +
    Object.entries(choices).map(([key, [label]]) => {
      const active = selected.includes(key);
      return '<button type="button" data-shortcut="' + key + '"' +
        (!active && selected.length >= preferredSlots.length ? " disabled" : "") +
        "><strong>" + label + "</strong><span>" + (active ? "제거" : "추가") + "</span></button>";
    }).join("") + '</div><a class="page-home" href="#home">완료</a>');
  const editor = $("#shortcut-editor");
  renderShortcuts(editor);
  enableShortcutReordering(editor);
}

function navigate(route, replace = false) {
  if (location.hash === "#" + route) return;
  const next = new URL(location.href);
  next.hash = route;
  if (replace) history.replaceState(history.state, "", next);
  else history.pushState({ aimealBack: true }, "", next);
  renderRoute();
}

// 팀원 화면으로 연결 (각 담당 화면 주소)
const teamPages = {
  home: "/aimeal/",
  recipes: "/api/recipes/page?mode=fridge",
  timeline: "/aimeal/#timeline",
  shopping: "/api/shopping/page",
  budget: "/api/budget/page",
  receipt: "/api/receipt/page",
  account: "/api/profile/screen",
  share: "/api/profile/screen"
};

function openPanel(name) {
  if (teamPages[name]) { location.href = teamPages[name]; return; }
  if (!routeNames.has(name)) return;
  showMenuPreview(false);
  navigate(name);
}

function renderRoute(animate = true) {
  const route = location.hash.slice(1);
  const isChat = route === "chat";
  const recipe = route.startsWith("recipe/") && recipes.find(item => item.id === route.slice(7));
  const isFeature = Boolean(recipe || routeNames.has(route));
  const isHome = !isChat && !isFeature;
  showMenuPreview(false);
  $("#header-home").hidden = isHome;
  $("#page-back").hidden = isHome;
  home.hidden = !isHome;
  chat.hidden = !isChat;
  featurePage.hidden = !isFeature;
  closeTools();
  if (isHome) {
    panelBody.replaceChildren();
    if (form.parentElement !== home) home.insertBefore(form, home.querySelector(".examples"));
    setChatActive(false);
    renderShortcuts();
    if (animate) animatePage(home);
    return;
  }
  if (isChat) {
    panelBody.replaceChildren();
    if (form.parentElement !== $("#chat-composer")) $("#chat-composer").append(form);
    setChatActive(true);
    window.scrollTo(0, 0);
    scrollConversation();
    if (animate) {
      $("#chat-title").focus({ preventScroll: true });
      animatePage(chat);
    }
    return;
  }
  const featureIcon = choices[recipe ? "recipes" : route]?.[1] ?? extraIcons[route] ??
    (Object.hasOwn(sharingRoutes, route) ? choices.share[1] : null);
  const toolIcon = document.querySelector(`.tools [data-panel="${route}"] svg`);
  $("#panel-icon").innerHTML = featureIcon ? icon(featureIcon) : toolIcon.outerHTML;
  if (recipe) {
    showRecipe(recipe);
    fridgeRoute.refreshRecipe(recipe);
  }
  else if (route === "fridge") fridgeRoute.render();
  else if (route === "fridge/add") fridgeRoute.renderRegistration();
  else if (route === "shortcuts") showShortcutSettings();
  else if (route === "voice") showVoice();
  else if (route === "camera" || route === "attachment") showImageInput(route);
  else if (Object.hasOwn(sharingRoutes, route)) sharingRoutes[route]();
  else renderFeature(route);
  window.scrollTo(0, 0);
  $("#panel-title").focus({ preventScroll: true });
  if (animate) animatePage(featurePage);
}

let recipeQuery = "";
function showRecipeSearch() {
  showPanel("레시피 찾기", '<form class="panel-form matched-form" id="recipe-search"><label>재료 또는 메뉴 이름<input name="query" maxlength="160" placeholder="예: 두부" required></label><button class="primary" type="submit">검색</button></form><div id="recipe-matches" class="menu-list"></div>');
  const search = $("#recipe-search");
  search.elements.query.value = recipeQuery;
  function displayMatches() {
    setMode("search");
    const matches = matchRecipes(recipeQuery);
    setMode("chat");
    $("#recipe-matches").innerHTML = matches.map(recipe => '<button type="button" data-recipe="' + recipe.id +
      '"><strong>' + recipe.name + '</strong><span>' + recipe.time + '분</span></button>').join("") ||
      '<p class="detail" role="status">조건에 맞는 레시피가 없어요.</p>';
  }
  search.addEventListener("submit", event => {
    event.preventDefault();
    recipeQuery = search.elements.query.value.trim();
    if (recipeQuery) displayMatches();
  });
  if (recipeQuery) displayMatches();
}

function showVoice() {
  showPanel("음성 대화", '<p class="detail">샘플 음성 명령을 골라 대화 흐름을 체험하세요.</p><div class="menu-list">' +
    '<button type="button" data-voice-sample="먼저 먹을 재료 알려줘">먼저 먹을 재료 알려줘</button>' +
    '<button type="button" data-voice-sample="두부로 뭐 해 먹을까?">두부로 뭐 해 먹을까?</button></div>');
}

function showImageInput(route) {
  const camera = route === "camera";
  showPanel(camera ? "사진 촬영" : "이미지 첨부",
    '<p class="detail">' + (camera ? "영수증이나 제품을 촬영하세요. 기기에 따라 사진 선택기가 열릴 수 있어요." :
      "저장된 영수증이나 식재료 사진을 선택하세요.") + '</p>' +
    '<div class="panel-form"><label>' + (camera ? "사진 촬영" : "이미지 선택") +
    '<input id="image-input" type="file" accept="image/*"' + (camera ? ' capture="environment"' : "") +
    '></label></div><img id="image-preview" class="image-preview" alt="선택한 사진 미리 보기" hidden>' +
    '<button type="button" class="result-link" data-panel="receipt">영수증 스캔 페이지 열기</button>');
  $("#image-input").addEventListener("change", event => {
    const file = event.target.files[0];
    if (!file) return;
    const preview = $("#image-preview");
    const reader = new FileReader();
    reader.addEventListener("load", () => {
      if (!preview.isConnected || event.target.files[0] !== file) return;
      preview.src = reader.result;
      preview.hidden = false;
    });
    reader.readAsDataURL(file);
  });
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
  if (!chat.hidden) tools.hidden = true;
}
function setChatActive(active) {
  toggle.hidden = !active;
  tools.classList.toggle("menu-popover", active);
  tools.hidden = active;
  toggle.setAttribute("aria-expanded", "false");
  question.placeholder = active ? "이어서 물어보세요" : "두부로 뭐 해 먹을까?";
}
function scrollConversation() {
  chatHistory.scrollTop = chatHistory.scrollHeight;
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
  const sample = event.target.closest("[data-voice-sample]")?.dataset.voiceSample;
  if (sample) submitQuery(sample);
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && !menuPreview.hidden) {
    const focusWasInside = menuPreview.contains(document.activeElement);
    showMenuPreview(false);
    if (focusWasInside) menuTrigger.focus();
    return;
  }
  if (event.key === "Escape" && !chat.hidden && !tools.hidden) {
    closeTools();
    toggle.focus();
  }
});
$("#page-back").addEventListener("click", () => {
  if (history.state?.aimealBack) history.back();
  else if (location.hash === "#fridge/add") navigate("fridge", true);
  else location.href = "/aimeal/";  // 팀 홈 화면으로 연결
});
addEventListener("popstate", renderRoute);
addEventListener("pageshow", event => { if (event.persisted) renderRoute(false); });
setChatActive(false);
enableShortcutReordering(shortcuts);
if (!location.hash) history.replaceState(history.state, "", "#fridge");
renderRoute(false);
