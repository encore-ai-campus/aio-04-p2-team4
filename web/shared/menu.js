"use strict";

const aimealMenu = {
  fridge: ["내 냉장고", "M7 2h10a3 3 0 0 1 3 3v5H4V5a3 3 0 0 1 3-3Zm8 3v3h2V5ZM4 12h16v7a3 3 0 0 1-3 3H7a3 3 0 0 1-3-3Zm11 2v4h2v-4Z", "재고 확인과 재료 등록"],
  recipes: ["레시피 추천", "M10 2a8 8 0 0 1 6.5 12.7l5 5-2 2-5-5A8 8 0 1 1 10 2Zm0 3a5 5 0 1 0 0 10 5 5 0 0 0 0-10Z", "내 냉장고 재료로 만드는 메뉴"],
  shopping: ["장보기", "M2 3h4l1 4h15l-3 9H8L4 5H2Zm8 15a2 2 0 1 0 0 4 2 2 0 0 0 0-4Zm8 0a2 2 0 1 0 0 4 2 2 0 0 0 0-4Z", "필요한 재료 체크"],
  budget: ["식비 가계부", "M6 2h12l2 2v16l-2 2H6l-2-2V4Zm2 5v2h8V7Zm0 4v2h8v-2Zm0 4v2h5v-2Z", "월 예산과 구매 내역"],
  share: ["냉장고 구성원", "M8 3a4 4 0 1 1 0 8 4 4 0 0 1 0-8ZM1 21v-3a7 7 0 0 1 14 0v3ZM17 3a4 4 0 0 1 0 8h-1V9h1a2 2 0 0 0 0-4ZM17 13a6 6 0 0 1 6 6v2h-3v-2a3 3 0 0 0-3-3Z", "사용자 초대와 구성원 프로필"],
  timeline: ["활동 기록", "M12 2a10 10 0 1 1 0 20 10 10 0 0 1 0-20Zm-1 4v7l5 3 1-2-4-2V6Z", "등록과 요리 기록"]
};

// 전체 메뉴에 보일 항목: 냉장고 구성원(share)은 메뉴에서 뺌 (2026-12-11). aimealMenu.share는 아이콘용으로 남겨 둠
const aimealMenuHidden = new Set(["share"]);
function aimealMenuEntries() {
  return Object.entries(aimealMenu).filter(([key]) => !aimealMenuHidden.has(key));
}

function aimealMenuIcon(path) {
  return '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path fill-rule="evenodd" d="' + path + '"/></svg>';
}

function prepareAimealMenu(template) {
  const nav = template.content.querySelector("nav");
  aimealMenuHidden.forEach(key => nav.querySelector('[data-panel="' + key + '"]')?.remove());
  const rows = aimealMenuEntries().map(([key, [label, path, description]]) => {
    const button = nav.querySelector('[data-panel="' + key + '"]');
    const title = document.createElement("strong");
    title.innerHTML = aimealMenuIcon(path);
    title.append(label);
    button.prepend(title);
    if (!button.querySelector("span")) {
      const detail = document.createElement("span");
      detail.textContent = description;
      button.append(detail);
    }
    return button;
  });
  nav.replaceChildren(...rows);
}

function renderAimealTitleIcons() {
  const icons = {
    account: "M12 2a5 5 0 1 1 0 10 5 5 0 0 1 0-10ZM3 21a9 9 0 0 1 18 0Z",
    chat: "M4 3h16a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H9l-5 4v-4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Zm3 5v2h10V8Zm0 4v2h7v-2Z"
  };
  document.querySelectorAll("[data-title-icon]").forEach(title => {
    const key = title.dataset.titleIcon;
    const path = aimealMenu[key]?.[1] || icons[key];
    if (path) title.insertAdjacentHTML("afterbegin", aimealMenuIcon(path));
  });
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", renderAimealTitleIcons, {once:true});
} else {
  renderAimealTitleIcons();
}
