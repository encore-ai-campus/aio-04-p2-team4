"use strict";

const routeNames = new Set(["menu", "chat", "voice", "ingredients", "photo-analysis", "sharing-settings", ...Object.keys(choices), "account", "camera", "attachment", "shortcuts"]);
const extraIcons = {
  ingredients: choices.fridge[1],
  menu: "M4 5h16v2.5H4zm0 5.75h16v2.5H4zM4 16.5h16V19H4z",
  account: "M12 2a5 5 0 1 1 0 10 5 5 0 0 1 0-10ZM3 21a9 9 0 0 1 18 0Z",
  shortcuts: "M4 4h7v7H4Zm9 0h7v7h-7ZM4 13h7v7H4Zm11 0h2v2h3v2h-3v3h-2v-3h-2v-2h2Z"
};
function animatePage(page) {
  page.getAnimations().forEach(animation => animation.cancel());
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  page.animate(
    [{ offset: 0, transform: "translateY(24px)", opacity: .82 }, { offset: 1, transform: "none", opacity: 1 }],
    { duration: 240, easing: "cubic-bezier(.23, 1, .32, 1)" }
  );
}

function navigate(route) {
  if (location.hash === "#" + route) return;
  const next = new URL(location.href);
  next.hash = route;
  history.pushState({ aimealBack: true }, "", next);
  renderRoute();
}

// 팀원 화면으로 연결 (각 담당 화면 주소)
const teamPages = {
  fridge: "/fridge/",
  recipes: "/api/recipes/page",
  shopping: "/api/shopping/page",
  budget: "/api/budget/page",
  receipt: "/api/receipt/page",
  account: "/api/profile/screen?next=%2Faimeal%2F",
  share: "/api/profile/screen"
};

// 홈에서 로그인·마이페이지가 필요할 때 팀 화면으로 연결 (home-activity-bridge.js의 연결 지점)
window.aimealIntegration = {
  ...window.aimealIntegration,
  navigate(feature, detail = {}) {
    let url = teamPages[feature] || (["login", "profile", "sharing-settings"].includes(feature) ? "/api/profile/screen" : "");
    if (feature === 'login') url = '/api/profile/screen?view=login&next=' + encodeURIComponent('/aimeal/');
    if (feature === 'recipes') {
      url = detail.recipeId ? '/api/recipes/page/detail/' + encodeURIComponent(detail.recipeId) : '/api/recipes/page';
      const fid = typeof activeFridge !== 'undefined' ? activeFridge : null;
      if (fid) url += '?fridge_id=' + encodeURIComponent(fid) + (detail.recipeId ? '' : '&mode=fridge');
    }
    if (url) { location.href = url; return; }
    showPanel(choices[feature]?.[0] || "계정", '<p class="detail">팀의 해당 화면과 연결할 위치입니다.</p>');
  }
};

function openPanel(name) {
  if (name === 'recipes') { window.aimealIntegration.navigate('recipes'); return; }
  if (teamPages[name]) { location.href = teamPages[name]; return; }
  if (name === "voice") { openVoiceInput(); return; }
  if (!routeNames.has(name)) return;
  showMenuPreview(false);
  navigate(name);
  if (name === "camera" && location.hash === "#camera") startCameraCapture();
}

function renderRoute(animate = true) {
  stopCameraCapture();
  stopVoiceCapture();
  stopIngredientReview();
  stopPhotoAnalysis();
  let route = location.hash.slice(1);
  window.setActivityChatVisible?.(route === 'timeline');
  if (route === "public") { history.replaceState(null, "", "#home"); route = "home"; }
  if (route === "receipt") {
    history.replaceState(history.state, "", location.pathname + location.search);
    route = "home";
  }
  const member = route.startsWith("member/") && state.members.find(item => String(item.id) === route.slice(7));
  const recipe = route.startsWith("recipe/") && recipes.find(item => item.id === route.slice(7));
  const isFeature = Boolean(recipe || member || routeNames.has(route));
  const isChat = route === "chat";
  $(".site-header").classList.toggle("aimeal-header", isFeature);
  mountChatComposer(isChat);
  showMenuPreview(false);
  $("#header-home").hidden = !isFeature;
  $("#page-back").hidden = !isFeature;
  home.hidden = isFeature;
  featurePage.hidden = !isFeature;
  if (isChat) {
    featurePage.hidden = true;
    panelBody.replaceChildren();
    closeTools();
    updateChatView();
    scrollChatToLatest();
    $("#chat-title").focus({preventScroll:true});
    return;
  }
  if (!isFeature) {
    panelBody.replaceChildren();
    renderShortcuts();
    if (animate) animatePage(home);
    return;
  }
  closeTools();
  const featureIcon = choices[recipe ? "recipes" : member ? "share" : route]?.[1] ?? (route === "sharing-settings" ? choices.share[1] : extraIcons[route]);
  const toolIcon = document.querySelector(`.tools [data-panel="${route === 'photo-analysis' ? 'attachment' : route}"] svg`);
  $("#panel-icon").innerHTML = featureIcon ? icon(featureIcon) : toolIcon.outerHTML;
  if (member) showMemberProfile(member);
  else if (recipe) showRecipe(recipe);
  else if (route === "shortcuts") showShortcutSettings();
  else if (route === "camera" || route === "attachment") showImageInput(route);
  else if (route === "voice") showVoiceInput();
  else if (route === "ingredients") showIngredientReview();
  else if (route === "photo-analysis") showPhotoAnalysis();
  else renderFeature(route);
  window.scrollTo(0, 0);
  $("#panel-title").focus({ preventScroll: true });
  if (animate) animatePage(featurePage);
}

$("#page-back").addEventListener("click", () => {
  if (history.state?.aimealBack) history.back();
  else navigate("home");
});
addEventListener("popstate", () => renderRoute());
