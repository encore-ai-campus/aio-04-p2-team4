"use strict";

const fridgeRoute = (() => {
  const foodGroups = {
    produce: ["채소·과일", /토마토|대파|양파|감자|고구마|당근|호박|양배추|배추|상추|오이|깻잎|마늘|버섯|콩나물|시금치|브로콜리|고추|사과|배$|바나나|딸기|포도|귤|오렌지/, "M20 3c0 10-4 16-11 16-1 0-2-.2-3-.7L3 21l-1-1 3-3a7 7 0 0 1-1-3C4 7 10 3 20 3Zm-5 5c-3 1-6 3-8 7l1.3.8c2-3 4.2-5 7.7-6.6Z"],
    meat: ["육류", /소고기|쇠고기|돼지|삼겹|목살|닭|오리고기|양고기|한우|불고기|다짐육/, "M14 2a7 7 0 0 1 1 14l-3 1-3 3a2.4 2.4 0 1 1-4-2 2.4 2.4 0 0 1 .8-4.5l3-3 .5-3.1A6 6 0 0 1 14 2Zm3 4a1.3 1.3 0 1 0 0 2.6A1.3 1.3 0 0 0 17 6Z"],
    seafood: ["수산물", /고등어|연어|오징어|문어|새우|조개|홍합|굴$|멸치|갈치|명태|전복|김$|미역/, "M14 5c4 0 7 3 9 7-2 4-5 7-9 7-3 0-6-2-8-4l-5 4V5l5 4c2-2 5-4 8-4Zm4 5a1.3 1.3 0 1 0 0 2.6 1.3 1.3 0 0 0 0-2.6Z"],
    dairy: ["유제품·달걀", /우유|치즈|요거트|요구르트|버터|달걀|계란|생크림/, "M12 2c-4 0-8 7-8 12a8 8 0 1 0 16 0c0-5-4-12-8-12Zm-3 9c-1 1.5-1.5 3.5-1 5l1.7-.5c-.2-1 .2-2.5.8-3.7Z"],
    pantry: ["가공식품·공산품", /두부|햄|소시지|어묵|참치캔|통조림|라면|파스타|간장|된장|고추장|설탕|소금|식용유|밀가루|과자|음료/, "M4 3h16l2 5H2Zm-2 7h20v9a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2Zm7 3v2h6v-2Z"],
    other: ["기타", null, "M4 4h7v7H4Zm9 0h7v7h-7ZM4 13h7v7H4Zm9 0h7v7h-7Z"]
  };
  const storageGroups = {
    frozen: ["냉동보관", "M12 2v20M3.34 7l17.32 10M3.34 17 20.66 7M9 4l3 3 3-3M9 20l3-3 3 3M4 10l4-1-1-4m13 9-4 1 1 4M4 14l4 1-1 4m13-9-4-1 1-4"],
    refrigerated: ["냉장보관", "M6 10h12M9 6v1m0 6v3M7 21v1m10-1v1M8 3h8a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Z"],
    room_temperature: ["실온보관", "M3 10l9-7 9 7M5 9v11h14V9M10 20v-6h4v6"]
  };
  const collapsedStorageGroups = new Set();
  let saving = false;

  async function request(path = "", method = "GET", body) {
    const response = await fetch("/api/fridge/items" + path, {
      method,
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: "no-store"
    });
    if (response.status === 401) {  // 로그인 만료: 로그인 화면으로 갔다가 냉장고로 돌아옴
      location.href = "/api/profile/screen?next=" + encodeURIComponent(location.pathname + location.hash);
    }
    if (!response.ok) {
      const error = new Error(`냉장고 API 오류 (${response.status})`);
      error.status = response.status;
      throw error;
    }
    return response.status === 204 ? undefined : response.json();
  }

  function toInventoryItem(item) {
    const today = new Date(Date.now() + 9 * 3600000).toISOString().slice(0, 10);
    return {
      ...item,
      days: item.expires_on ? (Date.parse(item.expires_on) - Date.parse(today)) / 86400000 : null
    };
  }

  async function registerItems(items) {
    const registered = await fridgeRegistration.register(items);
    const existing = new Set(state.inventory.map(item => String(item.id)));
    state.inventory.push(...registered.filter(item => !existing.has(String(item.id))).map(toInventoryItem));
  }

  function groupFood(name) {
    return Object.keys(foodGroups).find(group => foodGroups[group][1]?.test(name)) ?? "other";
  }

  function createItem(name, amount, unit, group, expires_on = null) {
    return {
      name: name === "계란" ? "달걀" : name,
      amount,
      unit,
      expires_on,
      group: Object.hasOwn(foodGroups, group) ? group : groupFood(name)
    };
  }

  function getMemos(item) {
    return item.memos ?? [];
  }

  function renderFridgeItem(item, index) {
    const name = escapeText(item.name);
    const expiry = item.expires_on?.slice(2).replaceAll("-", ". ") ?? "소비기한 미등록";
    const days = toInventoryItem(item).days;
    const countdown = days === null || !Number.isFinite(days) ? ""
      : days === 0 ? "D-day" : days > 0 ? `D-${days}` : `${Math.abs(days)}일 지남`;
    const memos = getMemos(item);
    const memoId = position => `fridge-memo-${index}-${position}`;
    const badges = memos.map((_, position) => `<button class="fridge-memo-badge" type="button"
      aria-label="${name} 메모 ${position + 1}" aria-expanded="false" aria-controls="${memoId(position)}">M${position + 1}</button>`).join("");
    return `<div class="fridge-item" data-inventory-index="${index}">
      <div class="panel-row fridge-item-face">
        <label class="fridge-item-select">
          <input type="checkbox" value="${escapeText(item.id)}" aria-label="${name} 선택">
        </label>
        <div class="fridge-item-name">
          <div class="fridge-item-label"><strong>${name}</strong>${badges}</div>
          ${memos.map((memo, position) => `<div class="fridge-memo" id="${memoId(position)}" data-memo-index="${position}" hidden>
            <p class="detail fridge-memo-text">${escapeText(memo.text)}</p>
            <div class="fridge-memo-actions">
              <button type="button" data-fridge-action="memo-edit">메모 수정</button>
              <button type="button" data-fridge-action="memo-delete">삭제</button>
            </div>
          </div>`).join("")}
        </div>
        <span class="detail fridge-item-amount">${escapeText(amountLabel(item.amount, item.unit))}</span>
        <span class="detail fridge-item-expiry">${escapeText(expiry)}${countdown ? ` <span class="fridge-item-countdown">${escapeText(countdown)}</span>` : ""}</span>
        <button class="fridge-item-toggle" type="button" aria-label="${name} 관리" aria-expanded="false">···</button>
      </div>
      <div class="fridge-item-actions" inert>
        <button type="button" data-fridge-action="memo-add">메모 추가</button>
        <button type="button" data-fridge-action="item-edit">재료 수정</button>
        <button type="button" data-fridge-action="delete">재료 삭제</button>
      </div>
    </div>`;
  }

  document.addEventListener("click", event => {
    if (event.target.closest("button, a, input, label, summary, dialog, .fridge-item")) return;
    panelBody.querySelector('.fridge-select-toggle[aria-pressed="true"]')?.click();
  });

  document.addEventListener("keydown", event => {
    if (event.key !== "Escape" || panelBody.querySelector(".fridge-batch-dialog[open]")) return;
    const toggle = panelBody.querySelector('.fridge-select-toggle[aria-pressed="true"]');
    if (!toggle) return;
    toggle.click();
    toggle.focus();
  });

  function bindFridgeSelection(list, closeItemActions) {
    const toggle = panelBody.querySelector(".fridge-select-toggle");
    const deleteSelected = panelBody.querySelector(".fridge-delete-selected");
    const dialog = panelBody.querySelector(".fridge-batch-dialog");
    const cancel = dialog.querySelector("[data-fridge-cancel]");
    const submit = dialog.querySelector('[type="submit"]');
    const message = dialog.querySelector(".status");
    const selected = new Set();

    function updateDeleteButton() {
      deleteSelected.hidden = deleteSelected.disabled = selected.size === 0;
    }

    toggle.addEventListener("click", () => {
      if (saving || dialog.open) return;
      const selecting = list.classList.toggle("is-selecting");
      toggle.setAttribute("aria-pressed", String(selecting));
      if (selecting) {
        closeItemActions();
        return;
      }
      selected.clear();
      list.querySelectorAll(".fridge-item-select input:checked").forEach(input => { input.checked = false; });
      updateDeleteButton();
    });

    list.addEventListener("change", event => {
      const input = event.target;
      if (!input.matches(".fridge-item-select input")) return;
      if (input.checked) selected.add(input.value);
      else selected.delete(input.value);
      updateDeleteButton();
    });

    deleteSelected.addEventListener("click", () => {
      if (saving || !selected.size) return;
      dialog.querySelector("h2").textContent = `선택하신 ${selected.size}가지 재료를 삭제하시겠습니까?`;
      message.textContent = "";
      dialog.querySelector('[name="removal_reason"]').value = "";
      dialog.dataset.requestId = crypto.randomUUID();
      dialog.showModal();
    });
    cancel.addEventListener("click", () => dialog.close());
    dialog.addEventListener("cancel", event => {
      if (saving) event.preventDefault();
    });

    dialog.querySelector("form").addEventListener("submit", async event => {
      event.preventDefault();
      if (saving || !selected.size) return;
      const itemIds = [...selected];
      const items = state.inventory.filter(item => selected.has(item.id));
      saving = submit.disabled = cancel.disabled = true;
      dialog.querySelector('[name="removal_reason"]').disabled = true;
      submit.textContent = "삭제 중…";
      message.textContent = "";
      try {
        await request("/batch-delete", "POST", { item_ids: itemIds,
          reason: dialog.querySelector('[name="removal_reason"]').value, request_id: dialog.dataset.requestId });
      } catch {
        message.textContent = "선택한 재료를 삭제하지 못했어요. 다시 시도해 주세요.";
        return;
      } finally {
        saving = submit.disabled = cancel.disabled = false;
        dialog.querySelector('[name="removal_reason"]').disabled = false;
        submit.textContent = "삭제";
        if (message.textContent) submit.focus({ preventScroll: true });
      }

      state.inventory = state.inventory.filter(item => !selected.has(item.id));
      const reason = dialog.querySelector('[name="removal_reason"]').value;
      for (const item of items) {
        if (reason !== "correction") addActivity(item.name + " " + amountLabel(item.amount, item.unit) + (reason === "use" ? " 사용 완료" : " 폐기"));
      }
      saveState();
      if (!dialog.isConnected) return;
      dialog.close();
      showFridge();
      panelBody.querySelector(".status").textContent = `재료 ${itemIds.length}개를 삭제했어요.`;
      const next = panelBody.querySelector(".fridge-select-toggle:not(:disabled)")
        || panelBody.querySelector('[data-panel="fridge/add"]');
      next.focus({ preventScroll: true });
    });
  }

  function bindFridgeActions() {
    const list = panelBody.querySelector(".fridge-groups");
    if (!list) return;
    const dialog = panelBody.querySelector(".fridge-item-dialog");
    const memoField = dialog.querySelector("textarea");
    const itemFields = dialog.querySelector(".fridge-edit-fields");
    const editName = itemFields.querySelector('[name="edit_name"]');
    const editAmount = itemFields.querySelector('[name="edit_amount"]');
    const editUnit = itemFields.querySelector('[name="edit_unit"]');
    const editExpiry = itemFields.querySelector('[name="edit_expiry"]');
    const editStorage = itemFields.querySelector('[name="edit_storage"]');
    const quantity = dialog.querySelector(".fridge-delete-quantity");
    const mode = quantity.querySelector(".fridge-delete-modes");
    const sliderMode = mode.querySelector('[value="slider"]');
    const slider = quantity.querySelector('[name="quantity_slider"]');
    const direct = quantity.querySelector('[name="quantity_direct"]');
    const all = quantity.querySelector('[name="quantity_all"]');
    const selection = quantity.querySelector("output");
    let openRow = null;
    let editedRow;
    let editingMemo;
    let editingItem;
    let memoIndex;

    function updateQuantityControls() {
      const useSlider = sliderMode.checked;
      mode.disabled = all.checked;
      slider.disabled = all.checked || !useSlider;
      direct.disabled = all.checked || useSlider;
      slider.closest("label").hidden = !useSlider;
      direct.closest("label").hidden = useSlider;
      const item = state.inventory[Number(editedRow.dataset.inventoryIndex)];
      selection.textContent = amountLabel(all.checked ? item.amount : Number(slider.value), item.unit);
      const progress = (Number(slider.value) - Number(slider.min)) / (Number(slider.max) - Number(slider.min));
      slider.style.setProperty("--quantity-progress", `${all.checked ? 100 : progress * 100}%`);
    }

    mode.addEventListener("change", () => {
      if (!sliderMode.checked) direct.value = slider.value;
      else if (direct.value) slider.value = direct.value;
      updateQuantityControls();
    });
    all.addEventListener("change", updateQuantityControls);
    slider.addEventListener("input", updateQuantityControls);

    function setOpen(row, open) {
      if (open && openRow && openRow !== row) setOpen(openRow, false);
      row.classList.toggle("is-open", open);
      row.querySelector(".fridge-item-toggle").setAttribute("aria-expanded", String(open));
      row.querySelector(".fridge-item-actions").inert = !open;
      openRow = open ? row : openRow === row ? null : openRow;
    }

    bindFridgeSelection(list, () => {
      if (openRow) setOpen(openRow, false);
    });

    list.querySelectorAll(".fridge-item").forEach(row => {
      const face = row.querySelector(".fridge-item-face");
      const toggle = face.querySelector(".fridge-item-toggle");
      const actions = row.querySelector(".fridge-item-actions");
      let drag;
      let suppressClick = false;

      face.addEventListener("pointerdown", event => {
        if (!event.isPrimary || event.button !== 0 || list.classList.contains("is-selecting")) return;
        suppressClick = false;
        if (openRow && openRow !== row) setOpen(openRow, false);
        drag = { id: event.pointerId, x: event.clientX, y: event.clientY, open: openRow === row, width: actions.offsetWidth };
      });
      face.addEventListener("pointermove", event => {
        if (drag?.id !== event.pointerId) return;
        const dx = event.clientX - drag.x;
        const dy = event.clientY - drag.y;
        if (!drag.active) {
          if (Math.max(Math.abs(dx), Math.abs(dy)) < 8) return;
          if (Math.abs(dy) >= Math.abs(dx) || (!drag.open && dx > 0)) { drag = null; return; }
          drag.active = true;
          face.setPointerCapture(event.pointerId);
          row.classList.add("is-dragging");
        }
        const offset = Math.max(-drag.width, Math.min(0, (drag.open ? -drag.width : 0) + dx));
        face.style.setProperty("--fridge-drag-offset", offset + "px");
      });
      function finishDrag(event) {
        if (drag?.id !== event.pointerId) return;
        if (drag.active) {
          const dx = event.clientX - drag.x;
          const open = event.type === "pointerup" ? (drag.open ? dx < 38 : dx <= -38) : drag.open;
          setOpen(row, open);
          row.classList.remove("is-dragging");
          face.style.removeProperty("--fridge-drag-offset");
          suppressClick = true;
        }
        drag = null;
      }
      face.addEventListener("pointerup", finishDrag);
      face.addEventListener("pointercancel", finishDrag);
      face.addEventListener("lostpointercapture", finishDrag);
      face.addEventListener("pointerleave", event => {
        if (drag?.id === event.pointerId && !drag.active) drag = null;
      });
      toggle.addEventListener("click", event => {
        if (suppressClick && event.detail) return;
        setOpen(row, openRow !== row);
      });
      face.addEventListener("click", event => {
        if (suppressClick && event.detail) {
          event.stopPropagation();
          return;
        }
        const memoBadge = event.target.closest(".fridge-memo-badge");
        if (!memoBadge) return;
        const memo = document.getElementById(memoBadge.getAttribute("aria-controls"));
        memo.hidden = !memo.hidden;
        memoBadge.setAttribute("aria-expanded", String(!memo.hidden));
      });
      row.addEventListener("keydown", event => {
        if (event.key === "Escape" && openRow === row) {
          toggle.focus();
          setOpen(row, false);
        }
      });
    });

    list.addEventListener("click", async event => {
      const action = event.target.closest("[data-fridge-action]");
      if (!action || saving) return;
      editedRow = action.closest(".fridge-item");
      const index = Number(editedRow.dataset.inventoryIndex);
      const item = state.inventory[index];
      const memos = getMemos(item);
      const kind = action.dataset.fridgeAction;
      const memoPanel = action.closest(".fridge-memo");
      memoIndex = memoPanel ? Number(memoPanel.dataset.memoIndex) : memos.length;
      if (kind === "memo-delete") {
        const message = panelBody.querySelector(".status");
        saving = true;
        action.disabled = true;
        try {
          await request(`/${item.id}/memos/${memos[memoIndex].id}`, "DELETE");
        } catch {
          message.textContent = "메모를 삭제하지 못했어요. 다시 시도해 주세요.";
          return;
        } finally {
          saving = false;
          action.disabled = false;
        }
        item.memos = memos.filter((_, position) => position !== memoIndex);
        if (!list.isConnected) return;
        showFridge();
        panelBody.querySelector(".status").textContent = item.name + " 메모를 삭제했어요.";
        panelBody.querySelector(`[data-inventory-index="${index}"] .fridge-item-toggle`).focus();
        return;
      }
      editingItem = kind === "item-edit";
      editingMemo = kind === "memo-add" || kind === "memo-edit";
      const deleting = kind === "delete";
      const reasonFields = dialog.querySelector('.fridge-removal-reason');
      reasonFields.hidden = reasonFields.disabled = !deleting;
      reasonFields.querySelector('select').value = "";
      if (deleting) dialog.dataset.requestId = crypto.randomUUID();
      const chooseQuantity = deleting && item.amount > 1;
      const label = { "memo-add": " 메모 추가", "memo-edit": " 메모 수정", "item-edit": " 편집", delete: " 삭제" };
      dialog.querySelector("h2").textContent = chooseQuantity ? "삭제할 수량을 입력해주세요." : item.name + label[kind];
      memoField.closest("label").hidden = !editingMemo;
      memoField.required = editingMemo;
      memoField.value = kind === "memo-edit" ? memos[memoIndex].text : "";
      itemFields.hidden = itemFields.disabled = !editingItem;
      editName.value = item.name;
      editAmount.value = item.amount;
      const currentUnit = item.unit || '개';
      if (![...editUnit.options].some(option => option.value === currentUnit)) editUnit.add(new Option(currentUnit, currentUnit));
      editUnit.value = currentUnit;
      editExpiry.value = item.expires_on ?? "";
      editStorage.value = item.storage_method ?? "refrigerated";
      dialog.querySelector(".status").textContent = "";
      dialog.querySelector(".fridge-delete-confirm").hidden = !deleting || chooseQuantity;
      quantity.hidden = quantity.disabled = !chooseQuantity;
      if (chooseQuantity) dialog.setAttribute("aria-describedby", "fridge-delete-stock");
      else dialog.removeAttribute("aria-describedby");
      if (chooseQuantity) {
        quantity.querySelector(".fridge-delete-stock strong").textContent = item.name;
        quantity.querySelector(".fridge-delete-current .detail").textContent = amountLabel(item.amount, item.unit);
        sliderMode.checked = true;
        all.checked = false;
        slider.step = Number.isInteger(item.amount) ? "1" : "0.01";
        slider.min = Number.isInteger(item.amount) ? "1" : "0.01";
        slider.max = direct.max = String(item.amount);
        slider.value = direct.value = "1";
        updateQuantityControls();
      }
      dialog.querySelector('[type="submit"]').textContent = deleting ? "삭제" : "저장";
      dialog.showModal();
      const firstField = editingItem ? editName : editingMemo ? memoField : chooseQuantity ? slider : dialog.querySelector("[data-fridge-cancel]");
      firstField.focus({ preventScroll: true });
    });
    dialog.querySelector("[data-fridge-cancel]").addEventListener("click", () => dialog.close());
    dialog.addEventListener("cancel", event => {
      if (saving) event.preventDefault();
    });
    dialog.querySelector("form").addEventListener("submit", async event => {
      event.preventDefault();
      if (saving) return;
      const index = Number(editedRow.dataset.inventoryIndex);
      const item = state.inventory[index];
      const deleting = !editingMemo && !editingItem;
      const visibleRows = [...list.querySelectorAll("details[open] .fridge-item")];
      const position = visibleRows.indexOf(editedRow);
      const nextRow = editingMemo ? editedRow : visibleRows[position + 1] || visibleRows[position - 1];
      const focusIndex = nextRow ? Number(nextRow.dataset.inventoryIndex) : -1;
      const updatingMemo = editingMemo && memoIndex < getMemos(item).length;
      const deleteAmount = quantity.hidden || all.checked ? null
        : Number(sliderMode.checked ? slider.value : direct.value);
      const text = memoField.value.trim();
      if (editingMemo && !text) {
        memoField.value = "";
        memoField.reportValidity();
        return;
      }
      const name = editName.value.trim();
      if (editingItem && !name) {
        dialog.querySelector(".status").textContent = "재료 이름을 입력해 주세요.";
        editName.focus();
        return;
      }
      if (editingItem && Number(editAmount.value) <= 0) {
        dialog.querySelector(".status").textContent = "수량은 0보다 커야 해요.";
        editAmount.focus();
        return;
      }
      const buttons = dialog.querySelectorAll("button");
      const message = dialog.querySelector(".status");
      const submit = dialog.querySelector('[type="submit"]');
      let removed = false;
      saving = true;
      buttons.forEach(button => { button.disabled = true; });
      quantity.disabled = true;
      itemFields.disabled = true;
      dialog.querySelector('.fridge-removal-reason').disabled = true;
      memoField.readOnly = true;
      submit.textContent = deleting ? "삭제 중…" : "저장 중…";
      message.textContent = "";
      try {
        if (editingMemo) {
          const path = `/${item.id}/memos`;
          item.memos[memoIndex] = updatingMemo
            ? await request(`${path}/${item.memos[memoIndex].id}`, "PATCH", { text })
            : await request(path, "POST", { text });
        } else if (editingItem) {
          const payload = {
            amount: Number(editAmount.value),
            unit: editUnit.value,
            expires_on: editExpiry.value || null,
            storage_method: editStorage.value
          };
          if (name !== item.name) payload.name = name;
          const updated = await request(`/${item.id}`, "PATCH", payload);
          Object.assign(item, toInventoryItem(updated));
        } else {
          const reason = dialog.querySelector('[name="removal_reason"]').value;
          const removedAmount = deleteAmount ?? item.amount;
          const remaining = await request(`/${item.id}/remove`, "POST", {
            amount: deleteAmount, reason, request_id: dialog.dataset.requestId });
          removed = remaining === null;
          if (removed) state.inventory = state.inventory.filter(entry => entry.id !== item.id);
          else Object.assign(item, toInventoryItem(remaining));
          if (reason !== "correction") addActivity(item.name + " " + amountLabel(removedAmount, item.unit) + (reason === "use" ? " 사용 완료" : " 폐기"));
        }
      } catch (error) {
        message.textContent = deleting && error.status === 409
          ? "남은 수량이 달라졌어요. 냉장고를 다시 열어 확인해 주세요."
          : "변경 내용을 저장하지 못했어요. 다시 시도해 주세요.";
        return;
      } finally {
        saving = false;
        buttons.forEach(button => { button.disabled = false; });
        quantity.disabled = quantity.hidden;
        itemFields.disabled = itemFields.hidden;
        dialog.querySelector('.fridge-removal-reason').disabled = dialog.querySelector('.fridge-removal-reason').hidden;
        memoField.readOnly = false;
        submit.textContent = deleting ? "삭제" : "저장";
      }
      saveState();
      if (!dialog.isConnected) return;
      dialog.close();
      showFridge();
      panelBody.querySelector(".status").textContent = item.name + (editingMemo ? " 메모를 저장했어요."
        : editingItem ? " 재료 정보를 저장했어요." : " 삭제가 완료됐어요.");
      let nextIndex = removed || editingMemo ? focusIndex : index;
      if (removed && nextIndex > index) nextIndex -= 1;
      const nextRowElement = panelBody.querySelector(`[data-inventory-index="${nextIndex}"]`);
      const badge = editingMemo && nextRowElement?.querySelector(`[aria-controls="fridge-memo-${nextIndex}-${memoIndex}"]`);
      if (updatingMemo && badge) badge.click();
      const next = badge || nextRowElement?.querySelector(".fridge-item-toggle");
      (next || panelBody.querySelector('[data-panel="fridge/add"]')).focus();
    });
  }

  function showFridge({ loading = false } = {}) {
    const byGroup = new Map(Object.keys(storageGroups).map(group => [group, []]));
    state.inventory.forEach((item, index) => {
      if (item.amount <= 0) return;
      const group = byGroup.has(item.storage_method) ? item.storage_method : "refrigerated";
      byGroup.get(group).push(renderFridgeItem(item, index));
    });
    const groups = [...byGroup].filter(([, items]) => items.length).map(([group, items]) => {
      const [label, path] = storageGroups[group];
      return '<details class="fridge-group" data-storage="' + group + '"' + (collapsedStorageGroups.has(group) ? "" : " open") + '>' +
        `<summary><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${path}"/></svg>` +
        '<span>' + label + '</span><span class="fridge-count">' + items.length + '개 품목</span>' +
        '<svg class="fridge-chevron" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg></summary>' +
        '<div class="panel-list">' + items.join("") + '</div></details>';
    }).join("");
    const attachmentIcon = $('.tools [data-panel="attachment"] svg').outerHTML;
    showPanel("내 냉장고", `<div class="fridge-actions">
      <a class="fridge-toolbar-button" href="/aimeal/#attachment">${attachmentIcon}이미지 첨부</a>
      <button class="fridge-toolbar-button" type="button" data-panel="share">${icon("M12 2.75a3.75 3.75 0 1 1 0 7.5 3.75 3.75 0 0 1 0-7.5ZM4.75 6a2.75 2.75 0 1 1 0 5.5 2.75 2.75 0 0 1 0-5.5Zm14.5 0a2.75 2.75 0 1 1 0 5.5 2.75 2.75 0 0 1 0-5.5ZM1 17a4.5 4.5 0 0 1 6.45-4.06A7.45 7.45 0 0 0 5 18.5H2a1 1 0 0 1-1-1V17Zm22 0v.5a1 1 0 0 1-1 1h-3a7.45 7.45 0 0 0-2.45-5.56A4.5 4.5 0 0 1 23 17ZM6.5 18.5a5.5 5.5 0 0 1 11 0V20a1 1 0 0 1-1 1h-9a1 1 0 0 1-1-1v-1.5Z")}지인·가족 공유</button>
      <div class="fridge-inventory-actions">
        <button class="primary" type="button" data-panel="fridge/add">${icon(extraIcons["fridge/add"])}재료 등록</button>
        <button class="primary fridge-select-toggle" type="button" aria-pressed="false"${groups ? ' aria-controls="fridge-groups"' : " disabled"}>${icon("M4 11h16v2H4Z")}선택삭제</button>
      </div>
    </div>
    ${groups ? '<div class="fridge-groups" id="fridge-groups">' + groups + '</div>' : loading ? "" : '<p class="detail fridge-empty">냉장고에 등록된 재료가 없어요.</p>'}
    <button class="primary fridge-delete-selected" type="button" hidden disabled>선택한 재료삭제</button>
    <p class="status" role="status">${loading ? "냉장고 목록을 불러오는 중이에요." : ""}</p>
      <dialog class="fridge-dialog fridge-batch-dialog" aria-labelledby="fridge-batch-title">
        <form class="panel-form">
          <h2 id="fridge-batch-title"></h2>
          <label>삭제 사유<select name="removal_reason" required>
            <option value="">선택해 주세요</option><option value="use">사용 완료</option>
            <option value="discard">폐기</option><option value="correction">잘못 등록</option>
          </select></label>
          <p class="detail">사용 완료는 소비 통계에 반영해요. 잘못 등록은 활동 기록과 소비 통계에서 제외해요.</p>
          ${statusLine}
          <div class="fridge-dialog-actions">
            <button class="fridge-dialog-cancel" type="button" data-fridge-cancel>취소</button>
            <button class="primary" type="submit" autofocus>삭제</button>
          </div>
        </form>
      </dialog>
      <dialog class="fridge-dialog fridge-item-dialog" aria-labelledby="fridge-dialog-title">
        <form class="panel-form">
          <h2 id="fridge-dialog-title"></h2>
          <label>메모<textarea name="memo" rows="3" maxlength="200"></textarea></label>
          <fieldset class="fridge-edit-fields" hidden disabled>
            <label>재료 이름<input name="edit_name" type="text" required></label>
            <label>수량<input name="edit_amount" type="number" min="0" step="any" required></label>
            <label>단위<select name="edit_unit" required>${['개','모','팩','단','g','kg','mL','L','장','봉','병','캔','컵','큰술','작은술'].map(unit => `<option>${unit}</option>`).join('')}</select></label>
            <p class="detail">단위를 바꾸면 수량도 함께 확인해 주세요. 예: 1kg → 1000g (자동 환산하지 않아요.)</p>
            <label>보관방법<select name="edit_storage" required>${Object.entries(storageGroups).map(([value, [label]]) => `<option value="${value}">${label}</option>`).join("")}</select></label>
            <label>소비기한<input name="edit_expiry" type="date" min="0001-01-01" max="9999-12-31"></label>
          </fieldset>
          <p class="fridge-delete-confirm">냉장고 목록에서 이 재료를 삭제할까요?</p>
          <fieldset class="fridge-removal-reason" hidden disabled>
            <label>삭제 사유<select name="removal_reason" required>
              <option value="">선택해 주세요</option><option value="use">사용 완료</option>
              <option value="discard">폐기</option><option value="correction">잘못 등록</option>
            </select></label>
            <p class="detail">사용 완료는 소비 통계에 반영해요. 잘못 등록은 활동 기록과 소비 통계에서 제외해요.</p>
          </fieldset>
          <fieldset class="fridge-delete-quantity" hidden disabled>
            <p class="fridge-delete-stock" id="fridge-delete-stock">
              <strong></strong>
              <span class="fridge-delete-current">현재 수량 : <span class="detail"></span></span>
            </p>
            <fieldset class="fridge-delete-modes">
              <legend>입력 방식</legend>
              <label><input type="radio" name="quantity_mode" value="slider" checked>슬라이드</label>
              <label><input type="radio" name="quantity_mode" value="direct">직접 입력</label>
            </fieldset>
            <label class="fridge-delete-slider"><span>삭제 수량</span><output aria-hidden="true"></output><input name="quantity_slider" type="range"></label>
            <label hidden>삭제 수량<input name="quantity_direct" type="number" min="0.000001" step="any" required></label>
            <label class="fridge-delete-all"><input name="quantity_all" type="checkbox">전 수량 선택</label>
          </fieldset>
          ${statusLine}
          <div class="fridge-dialog-actions">
            <button class="fridge-dialog-cancel" type="button" data-fridge-cancel>취소</button>
            <button class="primary" type="submit">저장</button>
          </div>
        </form>
      </dialog>`);
    bindFridgeActions();
    panelBody.querySelectorAll(".fridge-group").forEach(group => group.addEventListener("toggle", () => {
      if (!group.isConnected) return;
      if (group.open) collapsedStorageGroups.delete(group.dataset.storage);
      else collapsedStorageGroups.add(group.dataset.storage);
    }));
  }

  function showRegistration() {
    let nextRowId = 0;
    const rowMarkup = (id) => `<fieldset class="fridge-registration-row">
      <legend>재료 <span></span></legend>
      <div class="panel-form-grid">
        <label>재료 이름<input name="name" placeholder="예: 양파" maxlength="32" required></label>
        <div class="fridge-registration-amount">
          <label for="fridge-amount-${id}">수량</label>
          <div class="fridge-amount-control">
            <input id="fridge-amount-${id}" name="amount" type="number" min="0.01" max="9999" step="0.01" value="1" required>
            <div class="fridge-amount-arrows">
              <button type="button" data-amount-step="1" aria-label="수량 1 늘리기">${icon("M6 15l6-6 6 6Z")}</button>
              <button type="button" data-amount-step="-1" aria-label="수량 1 줄이기">${icon("M6 9h12l-6 6Z")}</button>
            </div>
          </div>
        </div>
        <label>단위<select name="unit"><option>개</option><option>모</option><option>팩</option><option>단</option><option>g</option><option>mL</option></select></label>
      </div>
      <fieldset class="fridge-storage-options">
        <legend>보관방법</legend>
        ${Object.entries(storageGroups).map(([method, [label]]) =>
          `<label><input type="radio" name="storage_${id}" value="${method}"${method === "refrigerated" ? " checked" : ""}><span>${label}</span></label>`
        ).join("")}
      </fieldset>
      <label>소비기한<input name="expires_on" type="date" min="0001-01-01" max="9999-12-31"></label>
      <button class="fridge-registration-remove" type="button" data-remove-row>입력칸 제거</button>
    </fieldset>`;
    showPanel("재료 등록", `<form class="panel-form matched-form" id="fridge-inventory-form">
      <div class="fridge-registration-rows">${rowMarkup(nextRowId++)}</div>
      <button class="fridge-toolbar-button fridge-registration-add" type="button" data-add-row>
        ${icon(extraIcons["fridge/add"])}재료 추가
      </button>
      <button class="primary" type="submit">재료 등록</button>${statusLine}
    </form>`);
    const form = panelBody.querySelector("#fridge-inventory-form");
    const rows = form.querySelector(".fridge-registration-rows");
    const addButton = form.querySelector("[data-add-row]");
    function stepAmount(input, increment) {
      const current = input.valueAsNumber || 0;
      const next = Math.round((current + increment) * 100) / 100;
      if (next >= Number(input.min) && next <= Number(input.max)) input.valueAsNumber = next;
    }
    function updateRows() {
      [...rows.children].forEach((row, index) => {
        row.querySelector("legend span").textContent = index + 1;
        const remove = row.querySelector("[data-remove-row]");
        remove.hidden = rows.children.length === 1;
        remove.setAttribute("aria-label", `재료 ${index + 1} 입력칸 제거`);
      });
    }
    updateRows();
    let restoring = true;
    const initialSubmit = form.querySelector('[type="submit"]');
    initialSubmit.disabled = true;
    fridgeRegistration.pending().then(operation => {
      if (!form.isConnected || !operation) return;
      rows.replaceChildren();
      for (const item of operation.items) {
        rows.insertAdjacentHTML('beforeend',rowMarkup(nextRowId++));
        const row=rows.lastElementChild;
        const unit=row.querySelector('[name="unit"]');
        if (![...unit.options].some(option=>option.value===item.unit)) unit.append(new Option(item.unit,item.unit));
        for (const name of ['name','amount','unit','expires_on']) row.querySelector(`[name="${name}"]`).value=item[name] ?? '';
        for (const radio of row.querySelectorAll('.fridge-storage-options input')) radio.checked=radio.value===item.storage_method;
        row.dataset.registrationPayload=JSON.stringify(item);
      }
      updateRows();
      form.querySelector('.status').textContent='이전 등록 결과를 확인하지 못했어요. 원래 내용이 복원됐어요. 재료 등록을 누르면 같은 요청으로 확인하며, 이미 저장됐다면 다시 등록하지 않아요.';
    }).catch(error => {
      if (form.isConnected) form.querySelector('.status').textContent=error.message;
    }).finally(() => {restoring=false;if(form.isConnected) initialSubmit.disabled=false;});
    addButton.addEventListener("click", () => {
      rows.insertAdjacentHTML("beforeend", rowMarkup(nextRowId++));
      updateRows();
      rows.lastElementChild.querySelector('[name="name"]').focus();
    });
    rows.addEventListener("click", event => {
      const arrow = event.target.closest("[data-amount-step]");
      if (arrow) {
        const input = arrow.closest(".fridge-amount-control").querySelector("input");
        stepAmount(input, Number(arrow.dataset.amountStep));
        return;
      }
      const remove = event.target.closest("[data-remove-row]");
      if (!remove || rows.children.length === 1) return;
      const row = remove.closest("fieldset");
      const next = row.nextElementSibling || row.previousElementSibling;
      row.remove();
      updateRows();
      next.querySelector('[name="name"]').focus();
    });
    rows.addEventListener("keydown", event => {
      if (event.target.name !== "amount" || !["ArrowUp", "ArrowDown"].includes(event.key)) return;
      event.preventDefault();
      stepAmount(event.target, event.key === "ArrowUp" ? 1 : -1);
    });
    form.addEventListener("submit", async event => {
      event.preventDefault();
      if (saving || restoring) return;
      const emptyName = [...form.querySelectorAll('[name="name"]')].find(input => !input.value.trim());
      if (emptyName) {
        emptyName.value = "";
        emptyName.reportValidity();
        return;
      }
      const items = [...rows.children].map(row => {
        const { name, amount, unit, expires_on } = row.elements;
        const item = createItem(name.value.trim(), Number(amount.value), unit.value, "", expires_on.value || null);
        const original = row.dataset.registrationPayload && JSON.parse(row.dataset.registrationPayload);
        if (original && original.name === item.name) {item.group=original.group;item.ingredient_name=original.ingredient_name;}
        return { ...item, storage_method: row.querySelector(".fridge-storage-options :checked").value };
      });
      const submit = form.querySelector('[type="submit"]');
      saving = true;
      submit.disabled = true;
      try {
        await registerItems(items);
      } catch (error) {
        form.querySelector(".status").textContent = error.message || "등록 결과를 확인하지 못했어요. 같은 내용으로 다시 확인해 주세요.";
        return;
      } finally {
        saving = false;
        submit.disabled = false;
      }
      for (const item of items) {
        collapsedStorageGroups.delete(item.storage_method);
        addActivity(item.name + " 재고 등록");
      }
      saveState();
      if (!form.isConnected) return;
      navigate("fridge", true);
      panelBody.querySelector(".status").textContent = items.length === 1
        ? items[0].name + " 등록이 완료됐어요."
        : `재료 ${items.length}개를 등록했어요.`;
    });
  }

  async function render() {
    showFridge({ loading: true });
    const message = panelBody.querySelector(".status");
    const loadingMessage = message.textContent;
    const toolbar = panelBody.querySelector(".fridge-actions");
    const list = panelBody.querySelector(".fridge-groups");
    toolbar.inert = true;
    if (list) list.inert = true;
    try {
      const items = await request();
      if (!message.isConnected) return;
      state.inventory = items.map(toInventoryItem);
      const status = message.textContent === loadingMessage ? "" : message.textContent;
      showFridge();
      panelBody.querySelector(".status").textContent = status;
    } catch {
      if (message.isConnected) message.textContent = "냉장고 목록을 불러오지 못했어요. 다시 열어 주세요.";
    } finally {
      toolbar.inert = false;
      if (list) list.inert = false;
    }
  }

  async function consumeIngredients(ingredients, recipeId, requestId) {
    if (!recipeId || !requestId) throw new Error('실제 레시피와 조리 요청 번호가 필요해요.');
    const payload = ingredients.map(([name, amount, unit]) => ({ name, amount, unit }));
    const params = new URLSearchParams({recipe_id:recipeId,request_id:requestId});
    state.inventory = (await request("/consume?"+params, "POST", payload)).map(toInventoryItem);
  }

  async function refreshRecipe(recipe) {
    const message = panelBody.querySelector(".status");
    const action = panelBody.querySelector("[data-cook], [data-add-missing]");
    action.disabled = true;
    try {
      const items = await request();
      if (!message.isConnected) return;
      state.inventory = items.map(toInventoryItem);
      showRecipe(recipe);
    } catch {
      if (message.isConnected) {
        message.textContent = "냉장고 재고를 확인하지 못했어요.";
        action.disabled = false;
      }
    }
  }

  return { render, renderRegistration: showRegistration, createItem, registerItems, consumeIngredients, refreshRecipe };
})();
