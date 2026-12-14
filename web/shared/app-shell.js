"use strict";

function mountAimealWorkspacePicker(bar) {
  bar.innerHTML = `
    <button class="back-button" type="button" aria-label="냉장고 전환" title="냉장고 전환"
        aria-haspopup="dialog" aria-controls="workspace-dialog">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="M9 20.5H5a2 2 0 0 1-2-2v-13a2 2 0 0 1 2-2h7a2 2 0 0 1 2 2v5"/>
        <line x1="3" y1="9.5" x2="14" y2="9.5"/>
        <line x1="6" y1="6.2" x2="6" y2="7.2"/>
        <line x1="6" y1="12.5" x2="6" y2="15.2"/>
        <circle cx="14.2" cy="14" r="1.9"/>
        <path d="M11 20.5c0-1.9 1.4-3.1 3.2-3.1s3.2 1.2 3.2 3.1"/>
        <circle cx="19.2" cy="14.4" r="1.5"/>
        <path d="M18.6 18c1.4.3 2.4 1.2 2.4 2.5"/>
      </svg>
    </button>
    <dialog id="workspace-dialog" class="app-workspace-dialog" aria-labelledby="workspace-title">
      <h2 id="workspace-title">냉장고 전환</h2>
      <label for="active-fridge">사용 중인 냉장고</label>
      <select id="active-fridge" autofocus></select>
      <p class="app-workspace-status status" role="status"></p>
      <button class="app-workspace-close" type="button">닫기</button>
    </dialog>`;
  const trigger = bar.querySelector(".back-button");
  const dialog = bar.querySelector("dialog");
  const select = bar.querySelector("select");
  const status = bar.querySelector("[role=status]");
  const close = () => dialog.close();
  const hide = () => {
    close();
    status.textContent = "";
    bar.hidden = true;
  };
  trigger.addEventListener("click", () => dialog.showModal());
  dialog.querySelector(".app-workspace-close").addEventListener("click", close);
  dialog.addEventListener("click", event => {
    if (event.target !== dialog) return;
    const {left, right, top, bottom} = dialog.getBoundingClientRect();
    if (event.clientX < left || event.clientX > right || event.clientY < top || event.clientY > bottom) close();
  });
  return {
    select, status, close, hide,
    render(fridges, fridge) {
      if (!fridge) {
        hide();
        return;
      }
      if (select.length !== fridges.length || fridges.some((item, index) =>
        select.options[index].value !== String(item.id) || select.options[index].text !== item.name)) {
        select.replaceChildren(...fridges.map(item => new Option(item.name, item.id)));
      }
      select.value = fridge.id;
      select.dataset.activeFridge = fridge.id;
      trigger.title = `냉장고 전환 · ${fridge.name}`;
      trigger.setAttribute("aria-label", trigger.title);
      bar.hidden = false;
    }
  };
}

(() => {
  const header = document.querySelector("[data-app-header]");
  if (!header) return;
  const section = header.dataset.appHeader;
  if (section === "receipt" && (window !== window.top || new URLSearchParams(location.search).get("embed") === "1")) {
    header.hidden = true;
    window.aimealTheme.bind();
    return;
  }
  const fridge = section === "fridge";
  const account = section === "account";
  const accountControl = fridge
    ? '<button type="button" class="login" id="account" data-notifications-before>로그인</button>'
    : account
      ? '<button type="button" class="login" data-action="account" data-notifications-before>로그인</button>'
      : '<a class="login" data-notifications-before href="/api/profile/screen">로그인</a>';
  const fridgeHidden = fridge ? " hidden" : "";
  header.innerHTML = `
    <div class="header-actions">
      <button id="page-back" class="back-button" type="button" aria-label="뒤로 가기"${fridgeHidden}>
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m14 5-7 7 7 7"/></svg>
      </button>
      <button id="theme-toggle" class="back-button" type="button" aria-label="다크 모드" aria-pressed="false">
        <svg class="theme-moon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" aria-hidden="true"><path d="M20.6 14.3A8.7 8.7 0 0 1 9.7 3.4 8.8 8.8 0 1 0 20.6 14.3Z"/></svg>
        <svg class="theme-sun" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M4.9 4.9l1.4 1.4m11.4 11.4 1.4 1.4m0-14.2-1.4 1.4M6.3 17.7l-1.4 1.4"/></svg>
      </button>
      <div id="workspace-bar" class="app-workspace" hidden></div>
    </div>
    <a id="header-home" href="/aimeal/"${fridgeHidden}><img class="page-logo" data-theme-logo="/fridge/assets/aimeal_logo" width="670" height="208" alt="에이밀 홈"></a>
    <div class="header-right">${accountControl}</div>`;
  if (fridge) return; // Its back button and menu already have route handlers.
  window.aimealTheme.bind();

  const destinations = {
    fridge: "/fridge/",
    recipes: section === "recipe" ? "/api/recipes/page" : "/api/recipes/page?mode=fridge",
    shopping: "/api/shopping/page",
    budget: "/api/budget/page",
    share: "/api/profile/screen",
    timeline: "/aimeal/#timeline"
  };
  const current = section === "recipe" ? "recipes" : section;
  const menuIcon = aimealMenuIcon("M4 5h16v2.5H4zm0 5.75h16v2.5H4zM4 16.5h16V19H4z");
  const menu = document.createElement("div");
  menu.className = "aimeal-floating-menu";
  menu.innerHTML = `
    <button id="open-menu" type="button" aria-controls="menu-preview" aria-expanded="false">${menuIcon}전체 메뉴</button>
    <nav id="menu-preview" aria-label="전체 메뉴" hidden>${Object.entries(aimealMenu).filter(([key]) => key !== "share").map(([key, [label, path]]) =>
      '<a href="' + destinations[key] + '"' + (current === key ? ' aria-current="page"' : '') + '>' + aimealMenuIcon(path) + label + '</a>'
    ).join("")}</nav>`;
  const menuPage = document.createElement("main");
  menuPage.className = "aimeal-menu-page";
  menuPage.hidden = true;
  menuPage.setAttribute("aria-labelledby", "app-menu-title");
  menuPage.innerHTML = `
    <h1 id="app-menu-title" class="aimeal-page-title" tabindex="-1">${menuIcon}전체 메뉴</h1>
    <nav aria-label="전체 메뉴">${Object.entries(aimealMenu).filter(([key]) => key !== "share").map(([key, [label, path, description]]) =>
      '<a href="' + destinations[key] + '"><strong>' + aimealMenuIcon(path) + label + '</strong><span>' + description + '</span></a>'
    ).join("")}</nav>`;

  const trigger = menu.querySelector("#open-menu");
  const preview = menu.querySelector("#menu-preview");
  const title = menuPage.querySelector("h1");
  let previousScroll = 0;
  let closePreviewTimer;

  function showPreview(open) {
    clearTimeout(closePreviewTimer);
    preview.hidden = !open;
    trigger.setAttribute("aria-expanded", String(open));
  }

  function schedulePreviewClose() {
    clearTimeout(closePreviewTimer);
    closePreviewTimer = setTimeout(() => {
      if (!menu.matches(":hover") && !preview.contains(document.activeElement)) showPreview(false);
    }, 250);
  }

  function renderMenuPage() {
    const open = location.hash === "#menu";
    if (open === !menuPage.hidden) return;
    showPreview(false);
    if (open) previousScroll = window.scrollY;
    document.body.toggleAttribute("data-aimeal-menu-open", open);
    menuPage.hidden = !open;
    window.scrollTo(0, open ? 0 : previousScroll);
    (open ? title : trigger).focus({preventScroll:true});
  }

  function mountMenu() {
    document.body.append(menuPage, menu);
    renderMenuPage();
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", mountMenu, {once:true});
  } else {
    mountMenu();
  }
  addEventListener("popstate", renderMenuPage);
  addEventListener("hashchange", renderMenuPage);

  header.querySelector("#page-back").addEventListener("click", () => {
    if (location.hash === "#menu") {
      if (history.state?.aimealMenuBack) history.back();
      else {
        const url = new URL(location.href);
        url.hash = "";
        history.replaceState(history.state, "", url);
        renderMenuPage();
      }
      return;
    }
    const referrer = document.referrer && new URL(document.referrer);
    if (history.length > 1 && referrer?.origin === location.origin) history.back();
    else location.href = "/aimeal/";
  });

  trigger.addEventListener("click", () => {
    if (location.hash === "#menu") return;
    const url = new URL(location.href);
    url.hash = "menu";
    history.pushState({aimealMenuBack:true}, "", url);
    renderMenuPage();
  });

  menu.addEventListener("pointerenter", event => {
    if (event.pointerType === "mouse" && menuPage.hidden) showPreview(true);
  });
  menu.addEventListener("pointerleave", schedulePreviewClose);
  trigger.addEventListener("keydown", event => {
    if (!menuPage.hidden || event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    event.preventDefault();
    showPreview(true);
    preview.querySelector("a").focus();
  });
  document.addEventListener("click", event => {
    if (!menu.contains(event.target)) showPreview(false);
  });
  menu.addEventListener("focusout", event => {
    if (!menu.contains(event.relatedTarget) && !menu.matches(":hover")) showPreview(false);
  });
  menu.addEventListener("keydown", event => {
    if (event.key !== "Escape" || preview.hidden) return;
    event.preventDefault();
    showPreview(false);
    trigger.focus();
  });
})();
