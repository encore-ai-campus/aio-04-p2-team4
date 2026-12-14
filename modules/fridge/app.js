"use strict";

const recipes = [
  { id: "tomato-eggs", name: "토마토 달걀볶음", time: 12, tags: ["토마토", "달걀", "계란", "볶음"], ingredients: [["토마토", 1, "개"], ["달걀", 2, "개"]], steps: ["토마토를 한입 크기로 썰고 달걀을 풀어요.", "달걀을 부드럽게 볶아 잠시 덜어내요.", "토마토를 볶다가 달걀을 넣고 가볍게 섞어요."] },
  { id: "tofu-steak", name: "대파 두부구이", time: 15, tags: ["두부", "대파", "구이", "비건", "채식"], ingredients: [["두부", 1, "모"], ["대파", 0.5, "단"]], steps: ["두부의 물기를 닦아 도톰하게 썰어요.", "팬에서 앞뒤를 노릇하게 구워요.", "송송 썬 대파를 얹고 간을 맞춰요."] },
  { id: "tomato-tofu", name: "토마토 두부볶음", time: 10, tags: ["두부", "토마토", "볶음", "비건", "채식"], ingredients: [["두부", 1, "모"], ["토마토", 2, "개"]], steps: ["두부와 토마토를 먹기 좋게 썰어요.", "두부를 먼저 노릇하게 구워요.", "토마토를 넣고 숨이 죽을 정도로 볶아요."] },
  { id: "scallion-eggs", name: "대파 달걀말이", time: 10, tags: ["대파", "달걀", "계란", "말이"], ingredients: [["대파", 0.5, "단"], ["달걀", 3, "개"]], steps: ["달걀을 풀고 송송 썬 대파를 섞어요.", "팬에 달걀물을 얇게 부어 익혀요.", "가장자리부터 말아 먹기 좋게 썰어요."] },
  { id: "tofu-stew", name: "매콤한 두부조림", time: 18, tags: ["두부", "대파", "조림", "매콤", "매운", "비건", "채식"], ingredients: [["두부", 1, "모"], ["대파", 0.5, "단"], ["양파", 1, "개"]], steps: ["두부를 썰어 팬에 올리고 양파와 대파를 손질해요.", "고춧가루와 간장으로 양념해 물을 조금 넣어요.", "두부에 양념이 배도록 자작하게 졸여요."] }
];
const initialState = {
  profile: "",
  inventory: [],
  shopping: [{ name: "양파 1개", checked: false }],
  timeline: [],
  budget: 400000
};
const storageKey = "aimeal-page-demo-v1";
function readState() {
  try {
    const stored = JSON.parse(localStorage.getItem(storageKey));
    if (stored && Array.isArray(stored.shopping) && Array.isArray(stored.timeline)) {
      return { ...stored, inventory: [] };
    }
  } catch { /* Keep the demo usable in private browsing. */ }
  return structuredClone(initialState);
}
let state = readState();
let mode = "chat";
let lastRecipeIds = [];
const $ = (selector) => document.querySelector(selector);
const form = $("#ask");
const question = $("#question");
const featurePage = $("#panel");
const panelBody = $("#panel-body");
const money = new Intl.NumberFormat("ko-KR");
const escapeText = (value) => String(value).replace(/[&<>"']/g, (char) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
})[char]);
const won = (amount) => money.format(amount) + "원";
const amountLabel = (amount, unit) => String(Math.round(amount * 1000) / 1000) + unit;
const messageTime = new Intl.DateTimeFormat("ko-KR", { dateStyle: "short", timeStyle: "short" });
function saveState() {
  try {
    const { inventory, ...localState } = state;
    const stored = JSON.parse(localStorage.getItem(storageKey));
    localStorage.setItem(storageKey, JSON.stringify({ ...stored, ...localState }));
  } catch { /* Session state is already updated. */ }
}
function nearingExpiry() {
  return state.inventory.filter(({ days, amount }) => days !== null && days >= 0 && amount > 0)
    .sort((a, b) => a.days - b.days);
}
function stock(name, unit) {
  return state.inventory.filter((item) => item.name === name && item.unit === unit && (item.days === null || item.days >= 0))
    .reduce((sum, item) => sum + item.amount, 0);
}
function missingItems(recipe) {
  return recipe.ingredients.flatMap(([name, amount, unit]) => {
    const short = amount - stock(name, unit);
    return short > 0 ? [name + " " + amountLabel(short, unit)] : [];
  });
}
function addActivity(label) {
  state.timeline.unshift({ label, when: new Date().toLocaleString("ko-KR", { dateStyle: "short", timeStyle: "short" }) });
  state.timeline = state.timeline.slice(0, 30);
}
function setMode(next) {
  mode = next;
  document.querySelectorAll("[data-mode]").forEach((button) => {
    button.setAttribute("aria-pressed", String(button.dataset.mode === next));
  });
  question.placeholder = next === "search" ? "재료나 메뉴 이름을 입력하세요" : "두부로 뭐 해 먹을까?";
}
function matchRecipes(query) {
  const limit = Number(query.match(/(\d+)\s*분/)?.[1]) || Infinity;
  const requested = [...new Set(recipes.flatMap(({ tags }) => tags).filter((tag) => query.includes(tag)))];
  const vegan = /비건|채식/.test(query);
  const excluded = ["달걀", "계란", "두부", "토마토", "대파", "양파"].filter((name) =>
    new RegExp(name + "(?:은|는|을|를|이|가)?\\s*(?:빼|제외|없이|알레르기)").test(query)
  ).map((name) => name === "계란" ? "달걀" : name);
  const urgent = nearingExpiry().filter((item) => item.days <= 2).map((item) => item.name);
  const tokens = query.trim().split(/\s+/);
  if (mode === "search" && tokens.length && !requested.length && !Number.isFinite(limit)
      && !recipes.some((recipe) => tokens.some((word) => word.length > 1 && recipe.name.includes(word)))) return [];
  return recipes.filter((recipe) => recipe.time <= limit
      && (!vegan || recipe.tags.includes("비건"))
      && !recipe.ingredients.some(([name]) => excluded.includes(name))
      && (!requested.length || requested.some((tag) => recipe.tags.includes(tag))))
    .sort((a, b) => {
      const score = (recipe) => requested.filter((tag) => recipe.tags.includes(tag)).length * 8
        + urgent.filter((name) => recipe.ingredients.some(([item]) => item === name)).length * 4
        - missingItems(recipe).length * 5;
      return score(b) - score(a) || a.time - b.time;
    }).slice(0, 3);
}
function answer(query) {
  if (mode === "chat" && /식비|가계부|예산/.test(query)) {
    return { text: "샘플 지출은 " + won(150000) + "이고 남은 식비는 " + won(state.budget - 150000) + "이에요.", panel: "budget", label: "식비 가계부 열기" };
  }
  if (mode === "chat" && /먼저 먹을|소비기한|임박|뭐가 있|재고|냉장고 보여/.test(query)) {
    const first = nearingExpiry()[0];
    return { text: first ? first.name + "를 먼저 써보세요. 냉장고에 " + amountLabel(first.amount, first.unit) + " 남아 있고 소비기한은 " + (first.days ? first.days + "일 뒤" : "오늘") + "예요." : "기한이 등록된 재료가 없어요. 냉장고에서 재료를 확인해 보세요.", panel: "fridge", label: "내 냉장고 열기" };
  }
  if (mode === "chat" && /장보기|뭐 사|장바구니/.test(query)) {
    return { text: "지금 장보기 목록에 " + state.shopping.filter((item) => !item.checked).length + "개가 있어요.", panel: "shopping", label: "장보기 목록 열기" };
  }
  if (mode === "chat" && /등록|추가/.test(query)) {
    return { text: "냉장고에서 재료 이름과 수량을 확인한 뒤 등록할 수 있어요.", panel: "fridge", label: "재료 등록 화면 열기" };
  }
  if (mode === "chat" && /활동|조리 기록|타임라인/.test(query)) {
    return { text: "등록하고 사용한 재료와 요리한 메뉴를 활동 기록에서 볼 수 있어요.", panel: "timeline", label: "활동 기록 열기" };
  }
  if (mode === "chat" && /첫 번째|첫번째|그 메뉴/.test(query) && lastRecipeIds.length) {
    return { text: "앞서 추천한 첫 메뉴예요.", matches: recipes.filter((recipe) => recipe.id === lastRecipeIds[0]) };
  }
  if (mode === "chat" && !/요리|메뉴|레시피|추천|먹|분|밥|매콤|비건|채식/.test(query)
      && !recipes.some(({ tags }) => tags.some((tag) => query.includes(tag)))) {
    return { text: "이 데모에서는 재료 관리와 집밥 질문을 할 수 있어요. “15분 안에 만들 수 있는 메뉴”나 “먼저 먹을 재료 알려줘”를 물어보세요." };
  }
  const matches = matchRecipes(query);
  return { matches, text: matches.length
    ? (mode === "search" ? "샘플 레시피에서 " + matches.length + "개를 찾았어요." : "냉장고 속 재료를 살펴보고, 지금 만들기 좋은 메뉴를 골랐어요.")
    : "조건에 맞는 샘플 레시피가 없어요. 두부, 토마토 또는 달걀로 찾아보세요." };
}
function submitQuery(value) {
  const query = value.trim();
  if (!query) { question.focus(); return; }
  navigate("chat");
  const result = answer(query);
  if (result.matches?.length) lastRecipeIds = result.matches.map((recipe) => recipe.id);
  const entry = document.createElement("article");
  entry.className = "chat-exchange";
  const now = new Date();
  const timestamp = '<time class="chat-time" datetime="' + now.toISOString() + '">' + messageTime.format(now) + '</time>';
  entry.innerHTML = '<div class="chat-message chat-user"><span class="chat-speaker">나</span><div class="chat-bubble"><p>' +
    escapeText(query) + '</p></div>' + timestamp + '</div><div class="chat-message chat-assistant"><span class="chat-speaker">에이밀</span>' +
    '<div class="chat-bubble"><p>' + escapeText(result.text) + '</p></div>' + timestamp + '</div>';
  const answerBubble = entry.querySelector(".chat-assistant .chat-bubble");
  if (result.panel) {
    answerBubble.insertAdjacentHTML("beforeend", '<button class="result-link" type="button" data-panel="' + result.panel + '">' + result.label + '</button>');
  }
  for (const recipe of result.matches || []) {
    const missing = missingItems(recipe);
    const availability = missing.length ? " · 추가 재료 " + missing.join(", ") : " · 냉장고 재료로 가능";
    answerBubble.insertAdjacentHTML("beforeend", '<button class="result-link" type="button" data-recipe="' + recipe.id + '">' + recipe.name + " · " + recipe.time + "분" + escapeText(availability) + "</button>");
  }
  $("#conversation").append(entry);
  $("#chat-empty").hidden = true;
  $("#clear-results").hidden = false;
  question.value = "";
  question.focus({ preventScroll: true });
  scrollConversation();
}
function rows(items) {
  return '<div class="panel-list">' + items.map(([name, value]) =>
    '<div class="panel-row"><strong>' + escapeText(name) + '</strong><span class="detail">' + escapeText(value) + "</span></div>"
  ).join("") + "</div>";
}
function showPanel(title, markup) {
  $("#panel-heading").textContent = title;
  panelBody.innerHTML = markup;

}
const statusLine = '<p class="status" role="status"></p>';
function showShopping() {
  const list = state.shopping.map((item, index) => '<label class="checkline"><input type="checkbox" data-shopping="' + index + '"' +
    (item.checked ? " checked" : "") + "><span>" + escapeText(item.name) + "</span></label>").join("");
  showPanel("장보기", (list || '<p class="detail">장볼 재료가 없어요.</p>') +
    `<form class="panel-form matched-form" data-form="shopping"><label>장볼 재료<input name="name" placeholder="예: 우유 1팩" maxlength="48" required></label><button class="primary" type="submit">목록에 추가</button>${statusLine}</form>`);
}
function showBudget() {
  showPanel("식비 가계부", rows([["월 예산", won(state.budget)], ["샘플 지출", won(150000)], ["남은 식비", won(state.budget - 150000)]]) +
    `<form class="panel-form matched-form" data-form="budget"><label>월 예산 수정 (원)<input name="budget" type="number" min="0" max="100000000" value="${state.budget}" required></label><button class="primary" type="submit">예산 저장</button>${statusLine}</form>`);
}
function showAccount() {
  if (state.profile) {
    showPanel("내 계정", "<p>" + escapeText(state.profile) + "님, 에이밀에 오신 것을 환영해요.</p>" +
      '<p class="detail">이 브라우저에 저장한 데모 프로필이에요.</p><button class="button-text panel-action" type="button" data-logout>데모 프로필 나가기</button>');
    return;
  }
  showPanel("로그인", '<p class="detail">이름만 입력해 데모 프로필로 둘러보세요.</p>' +
    `<form class="panel-form" data-form="account"><label>이름<input name="name" placeholder="이름 입력" maxlength="24" required></label><button class="primary" type="submit">데모로 시작</button>${statusLine}</form>`);
}
function renderFeature(name) {
  if (name === "menu") showPanel("전체 메뉴", $("#menu-template").innerHTML);
  if (name === "receipt") showReceipt();
  if (name === "shopping") showShopping();
  if (name === "budget") showBudget();
  if (name === "account") showAccount();
  if (name === "timeline") showPanel("활동 기록", rows(state.timeline.map(({ label, when }) => [label, when])));
  if (name === "recipes") showRecipeSearch();
}
function showRecipe(recipe) {
  const missing = missingItems(recipe);
  showPanel(recipe.name, '<p class="detail">조리 시간 ' + recipe.time + "분 · 1인분</p>" +
    rows(recipe.ingredients.map(([name, amount, unit]) => [name, amountLabel(amount, unit)])) +
    '<ol class="steps">' + recipe.steps.map((step) => "<li>" + step + "</li>").join("") + "</ol>" +
    (missing.length ? '<p class="detail">부족한 재료 ' + escapeText(missing.join(", ")) + '</p><button class="primary panel-action" type="button" data-add-missing="' + recipe.id + '">장보기 목록에 담기</button>' :
    '<button class="primary panel-action" type="button" data-cook="' + recipe.id + '">요리 완료 및 재고 반영</button>') + statusLine);
}
async function completeCooking(recipe, button) {
  const message = panelBody.querySelector(".status");
  if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(recipe.id)) {
    message.textContent = "이 예시 레시피는 표준 재료 ID를 검증할 수 없어요. 레시피 추천 화면에서 실제 레시피를 선택해 주세요.";
    return;
  }
  button.disabled = true;
  try {
    button.dataset.cookRequestId ||= crypto.randomUUID();
    await fridgeRoute.consumeIngredients(recipe.ingredients, recipe.id, button.dataset.cookRequestId);
  } catch (error) {
    button.disabled = false;
    message.textContent = error.status === 409
      ? "재고가 부족해요. 냉장고를 확인해 주세요."
      : "재고를 차감하지 못했어요. 다시 시도해 주세요.";
    return;
  }
  addActivity(recipe.name + " 요리 완료 · 1인분");
  saveState();
  message.textContent = "재고를 차감하고 활동 기록에 저장했어요.";
}

form.addEventListener("submit", (event) => { event.preventDefault(); submitQuery(question.value); });
$("#open-menu").addEventListener("click", () => openPanel("menu"));
$("#account").addEventListener("click", () => openPanel("account"));
$("#clear-results").addEventListener("click", () => {
  $("#conversation").replaceChildren();
  $("#chat-empty").hidden = false;
  $("#clear-results").hidden = true;
  lastRecipeIds = [];
  question.focus();
});
document.addEventListener("click", (event) => {
  const button = event.target.closest("button");
  if (!button) return;
  if (button.dataset.mode) setMode(button.dataset.mode);
  if (button.dataset.prompt) { setMode("chat"); submitQuery(button.dataset.prompt); }
  if (button.dataset.panel) openPanel(button.dataset.panel);
  const recipeId = button.dataset.recipe || button.dataset.cook || button.dataset.addMissing;
  const recipe = recipes.find((item) => item.id === recipeId);
  if (recipe && button.dataset.recipe) navigate("recipe/" + recipe.id);
  if (recipe && button.dataset.cook) completeCooking(recipe, button);
  if (recipe && button.dataset.addMissing) {
    for (const item of missingItems(recipe)) {
      if (!state.shopping.some(({ name, checked }) => name === item && !checked)) state.shopping.push({ name: item, checked: false });
    }
    saveState();
    openPanel("shopping");
  }
  if (button.hasAttribute("data-logout")) { state.profile = ""; saveState(); showAccount(); }
});
panelBody.addEventListener("submit", (event) => {
  const kind = event.target.dataset.form;
  if (!kind) return;
  event.preventDefault();
  const values = new FormData(event.target);
  const name = String(values.get("name") || "").trim();
  if (kind !== "budget" && !name) { panelBody.querySelector(".status").textContent = "이름을 입력해 주세요."; return; }
  if (kind === "account") { state.profile = name; saveState(); showAccount(); return; }
  if (kind === "shopping") { state.shopping.push({ name, checked: false }); saveState(); showShopping(); }
  if (kind === "budget") { state.budget = Number(values.get("budget")); saveState(); showBudget(); }
  const message = panelBody.querySelector(".status");
  if (message) message.textContent = "저장했어요.";
});
panelBody.addEventListener("change", (event) => {
  const index = event.target.dataset.shopping;
  if (index !== undefined) { state.shopping[Number(index)].checked = event.target.checked; saveState(); }
});
