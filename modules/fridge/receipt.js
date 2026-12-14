"use strict";

const receiptUnits = ["개", "모", "팩", "단", "g", "mL"];
const sampleReceipt = {
  items: [
    { name: "양파", amount: 2, unit: "개", unitPrice: 1200, total: 2400, sourceRows: [2] },
    { name: "두부", amount: 1, unit: "모", unitPrice: 1800, total: 1800, sourceRows: [3] },
    { name: "우유", amount: 1, unit: "팩", unitPrice: 2700, total: 2700, sourceRows: [4] }
  ],
  lines: ["에이밀 마트", "상품명  단가  수량  금액", "양파  1,200  2  2,400",
    "두부  1,800  1  1,800", "우유  2,700  1  2,700", "합계  6,900"]
};

function showReceipt() {
  showPanel("영수증 스캔", `
    <button class="button-text" type="button" data-panel="fridge">← 내 냉장고</button>
    <form class="panel-form matched-form" id="receipt-scan">
      <label>영수증 사진<input name="photo" type="file" accept="image/jpeg,image/png,image/webp" required></label>
      <button class="primary" type="submit">PaddleOCR로 스캔</button>
    </form>
    <div class="receipt-actions">
      <button class="result-link" id="receipt-sample" type="button">샘플 결과로 체험</button>
      <a href="./assets/sample-receipt.png" download>테스트 영수증 다운로드</a>
    </div>
    ${statusLine}
    <div id="receipt-review"></div>
  `);
  const scanner = $("#receipt-scan");
  const message = panelBody.querySelector(".status");
  const sample = $("#receipt-sample");
  const review = $("#receipt-review");
  sample.addEventListener("click", () => {
    message.textContent = "샘플 결과예요. 품목을 확인하고 냉장고에 추가해 보세요.";
    renderReceiptReview(review, sampleReceipt);
  });
  scanner.addEventListener("submit", async (event) => {
    event.preventDefault();
    const file = scanner.elements.photo.files[0];
    if (!file) return;
    if (file.size > 8 * 1024 * 1024) {
      message.textContent = "8MB 이하의 이미지를 선택해 주세요.";
      return;
    }
    if (location.protocol === "file:") {
      message.textContent = "사진 스캔은 README에 있는 로컬 서버에서 실행해 주세요.";
      return;
    }
    const submit = scanner.querySelector("button");
    submit.disabled = sample.disabled = scanner.elements.photo.disabled = true;
    review.setAttribute("aria-busy", "true");
    review.innerHTML = `<div class="receipt-skeleton" aria-hidden="true">
      ${'<div class="receipt-skeleton-row"><span></span><span></span><span></span><span></span></div>'.repeat(3)}
    </div>`;
    message.textContent = "영수증을 읽고 있어요. 서버를 막 켰다면 모델 준비에 시간이 걸릴 수 있어요.";
    try {
      const response = await fetch("/api/receipt", {
        method: "POST", headers: { "Content-Type": file.type }, body: file
      });
      if (!response.headers.get("content-type")?.includes("application/json")) {
        throw new Error("README에 있는 영수증 스캔 서버로 접속해 주세요.");
      }
      const result = await response.json();
      if (!response.ok) throw new Error(result.error);
      if (!scanner.isConnected || featurePage.hidden) return;
      message.textContent = result.items.length
        ? `품목 ${result.items.length}건을 찾았어요. 영수증과 비교해 확인해 주세요.`
        : "품목을 자동으로 찾지 못했어요. 인식된 줄을 골라 품목으로 추가할 수 있어요.";
      renderReceiptReview(review, result);
    } catch (error) {
      review.replaceChildren();
      message.textContent = error instanceof TypeError
        ? "스캔 서버에 연결할 수 없어요. 로컬 서버가 실행 중인지 확인해 주세요."
        : error.message;
    } finally {
      review.querySelector(".receipt-skeleton")?.remove();
      review.removeAttribute("aria-busy");
      submit.disabled = sample.disabled = scanner.elements.photo.disabled = false;
    }
  });
}

function renderReceiptReview(review, { items, lines }) {
  review.innerHTML = `
    <form class="panel-form">
      <details class="receipt-source">
        <summary>인식된 줄에서 품목 고르기</summary>
        <label>영수증 내용<select name="source"></select></label>
        <button class="result-link" type="button" data-use-source>이 줄을 품목으로 추가</button>
      </details>
      <div class="receipt-items"></div>
      <div class="receipt-actions">
        <button class="result-link" type="button" data-add-row>품목 추가</button>
        <button class="primary" type="submit">내 냉장고에 추가</button>
      </div>
      ${statusLine}
    </form>
    <details><summary>인식 원문 보기</summary><pre class="receipt-original"></pre></details>
  `;
  review.querySelector("pre").textContent = lines.join("\n") || "인식된 텍스트가 없어요.";
  const editor = review.querySelector("form");
  const list = editor.querySelector(".receipt-items");
  const add = editor.querySelector("[data-add-row]");
  const message = editor.querySelector(".status");
  const source = editor.querySelector(".receipt-source");
  const sourcePicker = editor.elements.source;
  const parsedRows = new Set(items.flatMap((item) => item.sourceRows || []));
  const sourceLines = lines.filter((line, index) => !parsedRows.has(index) && /[가-힣a-zA-Z]/.test(line));
  for (const line of sourceLines) sourcePicker.add(new Option(line, line));
  source.hidden = !sourceLines.length;
  source.open = !items.length && sourceLines.length > 0;

  function appendItem({ name = "", amount = 1, unit = "개", unitPrice, total, needsReview } = {}) {
    const row = document.createElement("div");
    row.className = "receipt-item";
    row.innerHTML = `
      <label>품목<input name="name" maxlength="32" required></label>
      <label>수량<input name="amount" type="number" min="0.01" max="9999" step="0.01" required></label>
      <label>단위<select name="unit">${receiptUnits.map((value) => `<option>${value}</option>`).join("")}</select></label>
      <button class="result-link" type="button" aria-label="이 품목 제외">제외</button>
    `;
    if (unitPrice != null || total != null) {
      const prices = document.createElement("div");
      prices.className = "receipt-prices detail";
      const priceText = (price) => price == null ? "미확인" : won(price);
      prices.textContent = `단가 ${priceText(unitPrice)} · 금액 ${priceText(total)}`;
      if (needsReview) prices.textContent += " · 원본 영수증 확인 필요";
      row.append(prices);
    }
    row.querySelector("input[name=name]").value = name;
    row.querySelector("input[name=amount]").value = amount;
    row.querySelector("select").value = unit;
    row.querySelector("button").addEventListener("click", () => {
      row.remove();
      editor.querySelector('[type="submit"]').disabled = !list.childElementCount;
      add.focus();
    });
    list.append(row);
    editor.querySelector('[type="submit"]').disabled = false;
    return row;
  }
  editor.querySelector('[type="submit"]').disabled = !items.length;
  items.forEach(appendItem);
  editor.querySelector("[data-use-source]").addEventListener("click", () => {
    const name = sourcePicker.value.trim().slice(0, 32);
    if (name) {
      const field = appendItem({ name }).querySelector("input");
      field.focus();
      field.select();
    }
  });
  add.addEventListener("click", () => appendItem().querySelector("input").focus());
  editor.addEventListener("submit", async (event) => {
    event.preventDefault();
    const submit = editor.querySelector('[type="submit"]');
    if (submit.disabled) return;
    const values = new FormData(editor);
    const names = values.getAll("name").map((name) => name.trim());
    if (!names.length || names.some((name) => !name)) {
      message.textContent = "추가할 품목 이름을 입력해 주세요.";
      return;
    }
    const amounts = values.getAll("amount").map(Number);
    const units = values.getAll("unit");
    const items = names.map((name, index) => fridgeRoute.createItem(name, amounts[index], units[index]));
    submit.disabled = true;
    try {
      await fridgeRoute.registerItems(items);
    } catch {
      message.textContent = "영수증 품목을 등록하지 못했어요. 다시 시도해 주세요.";
      return;
    } finally {
      submit.disabled = !list.childElementCount;
    }
    addActivity(`영수증으로 재고 ${names.length}건 등록`);
    saveState();
    if (!editor.isConnected) return;
    openPanel("fridge");
    panelBody.querySelector(".status").textContent = `영수증 품목 ${names.length}건을 냉장고에 추가했어요.`;
  });
}
