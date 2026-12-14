"use strict";

const sharingRoutes = {
  share: showSharing,
  "share-invite": showShareInvite,
  "share-select": showShareSelection,
  "share-review": showShareReview,
  public: showSharedPreview,
  "share-help": showShareHelp,
  "share-revoke": showShareRevoke,
  "sharing-settings": showSharingSettings,
  "sharing-settings-review": showSharingSettingsReview
};
const sharingOptions = ["일반 식단", "비건 선호"];
let shareDraft = [];
let settingsDraft;

function shareButton(label, route, primary = false) {
  return `<button type="button" class="${primary ? "primary" : "button-text"}" data-panel="${route}">${label}</button>`;
}

function sharedItems() {
  return state.share?.active && Array.isArray(state.share.items) ? state.share.items : [];
}

function shareItemRows(items) {
  return rows(items.map(({ name, amount, unit }) => [name, amountLabel(amount, unit)]));
}

function showSharing() {
  const items = sharedItems();
  showPanel("지인·가족 공유", `
    <div class="sharing-content">
      <p class="detail">가족의 공동 관리와 지인에게 재료를 공유하는 흐름을 체험할 수 있어요.</p>
      <section class="sharing-section" aria-labelledby="members-heading">
        <div class="sharing-heading">
          <h2 id="members-heading">내 냉장고 구성원</h2>
          ${shareButton("가족 초대", "share-invite")}
        </div>
        ${rows([[state.profile ? state.profile + " (나)" : "나", "소유자 · 재고와 예산 관리"], ["서연 (예시)", "구성원 · 재고 관리"]])}
        <p class="detail">개인 식단과 지출 기록은 구성원 목록에 표시되지 않아요.</p>
        ${shareButton("개인 정보·식단 설정", "sharing-settings")}
      </section>
      <section class="sharing-section" aria-labelledby="friends-heading">
        <h2 id="friends-heading">지인에게 재료 공유</h2>
        <p class="detail">선택한 재료의 이름과 수량만 읽기 전용으로 보여줘요.</p>
        ${items.length ? `
          <p class="detail">공유 미리보기에 ${items.length}개 품목이 있어요.</p>
          <div class="sharing-actions">${shareButton("공개 미리보기", "public", true)}
          ${shareButton("링크·카카오 안내", "share-help")}${shareButton("공유 해제", "share-revoke")}</div>
        ` : shareButton("새 공유 만들기", "share-select", true)}
      </section>
      <p class="detail">이 브라우저에서만 체험할 수 있는 데모예요.</p>
    </div>`);
}

function showShareInvite() {
  showPanel("가족 초대 미리보기", `
    <div class="sharing-content">
      <p>가족이 공동 냉장고에 참여하는 과정을 확인할 수 있어요.</p>
      <ol class="steps">
        <li>냉장고 소유자가 초대 링크를 만들어요.</li>
        <li>가족이 링크를 열고 로그인한 뒤 초대를 수락해요.</li>
        <li>부여받은 권한으로 공동 냉장고를 이용해요.</li>
      </ol>
      <p class="detail">실제 초대 링크 발급과 공동 관리는 서비스 연동 후 이용할 수 있어요.</p>
      ${shareButton("공유 관리로 돌아가기", "share", true)}
    </div>`);
}

function showShareSelection() {
  const available = state.inventory.filter(item => item.amount > 0);
  const selected = new Set(shareDraft.map(item => item.source));
  showPanel("공유할 재료 선택", `
    <div class="sharing-content">
      ${available.length ? `
        <p class="detail">공유할 품목을 고른 뒤 공개될 내용을 확인하세요.</p>
        <form class="panel-form matched-form" id="share-select-form">
          <fieldset class="sharing-selection">
            <legend class="sr-only">공유할 재료</legend>
            ${available.map((item, index) => `
              <label class="sharing-check">
                <input type="checkbox" name="item" value="${index}"${selected.has(item) ? " checked" : ""}>
                <span>${escapeText(item.name)}</span>
                <span class="detail">${escapeText(amountLabel(item.amount, item.unit))}</span>
              </label>
            `).join("")}
          </fieldset>
          <button class="primary" type="submit">선택 항목 확인</button>
          <p class="detail sharing-status" role="status"></p>
        </form>
      ` : `<p class="detail">공유할 재료가 없어요. 냉장고에 재료를 먼저 등록해 주세요.</p>${shareButton("내 냉장고 열기", "fridge", true)}`}
    </div>`);

  const form = $("#share-select-form");
  if (!form) return;
  form.addEventListener("submit", event => {
    event.preventDefault();
    const selection = new FormData(form).getAll("item").map(index => available[Number(index)]).filter(Boolean);
    if (!selection.length) {
      form.querySelector(".sharing-status").textContent = "공유할 재료를 하나 이상 선택해 주세요.";
      return;
    }
    shareDraft = selection.map(source => ({ name: source.name, amount: source.amount, unit: source.unit, source }));
    navigate("share-review");
  });
}

function showShareReview() {
  showPanel("공유 내용 확인", `
    <div class="sharing-content">
      ${shareDraft.length ? `
        <p class="detail">미리보기에 표시될 재료 목록이에요. 가격, 영수증과 구성원 정보는 포함되지 않아요.</p>
        ${shareItemRows(shareDraft)}
        <div class="sharing-actions">
          <button class="primary" id="share-confirm" type="button">확인하고 만들기</button>
          ${shareButton("선택 수정", "share-select")}
        </div>
      ` : `<p class="detail">공유할 재료를 먼저 골라 주세요.</p>${shareButton("재료 선택", "share-select", true)}`}
    </div>`);
  $("#share-confirm")?.addEventListener("click", () => {
    state.share = { active: true, items: shareDraft.map(({ name, amount, unit }) => ({ name, amount, unit })) };
    shareDraft = [];
    saveState();
    navigate("public", true);
  });
}

function showSharedPreview() {
  const items = sharedItems();
  showPanel("공유받은 냉장고 목록", `
    <div class="sharing-content">
      ${items.length ? `
        <h2>나눌 수 있는 재료</h2>
        <p class="detail">공유할 때 선택한 재료와 수량을 보여주는 읽기 전용 미리보기예요.</p>
        ${shareItemRows(items)}
      ` : "<p>현재 확인할 수 있는 공유 목록이 없어요.</p>"}
      ${shareButton("공유 관리로 돌아가기", "share")}
    </div>`);
}

function showShareHelp() {
  showPanel("링크·카카오 안내", `
    <div class="sharing-content">
      <p>지인이 받게 될 화면은 공개 미리보기에서 확인할 수 있어요.</p>
      <p class="detail">외부 링크 발급과 7일 만료 처리에는 서버 연동이 필요해요. 카카오 전송은 카카오 연동이 필요해요.</p>
      <div class="sharing-actions">${shareButton("공개 미리보기", "public", true)}${shareButton("공유 관리", "share")}</div>
    </div>`);
}

function showShareRevoke() {
  const active = sharedItems().length > 0;
  showPanel("공유 해제", `
    <div class="sharing-content">
      <p>${active ? "공유를 해제하면 미리보기 목록이 삭제돼요." : "해제할 공유 목록이 없어요."}</p>
      <div class="sharing-actions">${active ? '<button class="primary" id="share-revoke-confirm" type="button">공유 해제</button>' : ""}
        ${shareButton(active ? "취소" : "공유 관리", "share")}
      </div>
    </div>`);
  $("#share-revoke-confirm")?.addEventListener("click", () => {
    state.share = { active: false, items: [] };
    saveState();
    navigate("share", true);
  });
}

function showSharingSettings() {
  const preferences = settingsDraft ?? state.sharingPreferences ?? {};
  showPanel("개인 정보·식단 설정", `
    <div class="sharing-content">
      <p class="detail">식단 조건과 제외 재료를 저장하고 가족 요리 적용 여부를 선택할 수 있어요.</p>
      <form class="panel-form matched-form" id="sharing-settings-form">
        <label>이름<input name="name" placeholder="이름 입력" required maxlength="24" value="${escapeText(preferences.name ?? (state.profile || ""))}"></label>
        <label>추천 기본 조건<select name="diet">${sharingOptions.map(option => `<option${preferences.diet === option ? " selected" : ""}>${option}</option>`).join("")}</select></label>
        <label>제외 재료<input name="allergy" placeholder="예: 땅콩" maxlength="40" value="${escapeText(preferences.allergy ?? "")}"></label>
        <label class="sharing-check"><input type="checkbox" name="shared"${preferences.shared ? " checked" : ""}><span>가족 공동 요리에 내 제외 조건 적용 허용</span></label>
        <p class="detail">설정값만 저장되며 실제 추천과 가족 권한에는 연결되지 않아요.</p>
        <button class="primary" type="submit">변경 내용 확인</button>
        <p class="detail sharing-status" role="status"></p>
      </form>
      ${shareButton("공유 관리로 돌아가기", "share")}
    </div>`);
  const form = $("#sharing-settings-form");
  form.addEventListener("submit", event => {
    event.preventDefault();
    const values = new FormData(form);
    const name = String(values.get("name")).trim();
    if (!name) {
      form.querySelector(".sharing-status").textContent = "이름을 입력해 주세요.";
      form.elements.name.focus();
      return;
    }
    settingsDraft = {
      name,
      diet: String(values.get("diet")),
      allergy: String(values.get("allergy")).trim(),
      shared: values.has("shared")
    };
    navigate("sharing-settings-review");
  });
}

function showSharingSettingsReview() {
  showPanel("설정 변경 확인", `
    <div class="sharing-content">
      ${settingsDraft ? `
        ${rows([["이름", settingsDraft.name], ["추천 기본 조건", settingsDraft.diet],
          ["제외 재료", settingsDraft.allergy || "없음"], ["공동 적용", settingsDraft.shared ? "허용" : "허용 안 함"]])}
        <div class="sharing-actions"><button class="primary" id="sharing-settings-confirm" type="button">확인하고 저장</button>
          ${shareButton("설정 수정", "sharing-settings")}</div>
      ` : `<p class="detail">먼저 변경할 설정을 입력해 주세요.</p>${shareButton("식단 설정 열기", "sharing-settings", true)}`}
    </div>`);
  $("#sharing-settings-confirm")?.addEventListener("click", () => {
    const { name, diet, allergy, shared } = settingsDraft;
    state.profile = name;
    state.sharingPreferences = { diet, allergy, shared };
    settingsDraft = undefined;
    saveState();
    navigate("sharing-settings", true);
    $("#sharing-settings-form .sharing-status").textContent = "식단 설정을 저장했어요.";
  });
}
