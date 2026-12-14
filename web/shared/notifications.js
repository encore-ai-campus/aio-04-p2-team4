"use strict";

function mountNotificationCenter({anchor, context, refresh, markRead, openIngredient, openInvitation, reportError}) {
  const expiryDays = 3;
  const escape = value => String(value).replace(/[&<>"']/g, char =>
    ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'})[char]);
  const trigger = document.createElement("button");
  trigger.type = "button";
  trigger.id = "received-invites";
  trigger.className = "notification-button";
  trigger.hidden = true;
  trigger.setAttribute("aria-haspopup", "dialog");
  trigger.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9M10 21h4"/></svg><span class="notification-dot" aria-hidden="true" hidden></span>';
  anchor.before(trigger);
  const dot = trigger.querySelector(".notification-dot");
  let dialog;
  let readUser;
  const locallyRead = new Set();

  function currentNotifications() {
    const {user, fridge, name, inventory, invitations} = context();
    if (user !== readUser) {
      locallyRead.clear();
      readUser = user;
    }
    const food = user && fridge ? inventory.filter(item => item.amount > 0 && item.expiry &&
      Number.isInteger(item.days) && item.days >= 0 && item.days <= expiryDays)
      .sort((a, b) => a.days - b.days || a.id - b.id) : [];
    const invites = user ? invitations : [];
    const unread = [...invites, ...food].filter(item => !item.notificationRead && !locallyRead.has(item.notificationKey));
    return {user, fridge, name, food, invites, unread};
  }

  function render() {
    const {user, food, invites, unread} = currentNotifications();
    trigger.hidden = !user;
    const label = "알림, " + (invites.length ? "받은 초대 " + invites.length + "개" : "받은 초대 없음") +
      (food.length ? ", 소비기한 임박 재료 " + food.length + "개" : "") + ", 읽지 않은 알림 " + unread.length + "개";
    trigger.setAttribute("aria-label", label);
    trigger.title = label;
    dot.hidden = unread.length === 0;
  }

  function close(restoreFocus = true) {
    if (!dialog) return;
    dialog.close();
    dialog.remove();
    dialog = undefined;
    if (restoreFocus) trigger.focus();
  }

  async function run(button, task) {
    if (button.disabled) return;
    button.disabled = true;
    button.setAttribute("aria-busy", "true");
    const activeDialog = dialog;
    try {
      await task();
    } catch (error) {
      if (activeDialog && activeDialog === dialog) {
        dialog.querySelector(".notification-status").textContent = error.message;
      }
      reportError?.(error.message);
      if (!dialog && !reportError && !trigger.hidden) show(error.message, false);
    } finally {
      button.disabled = false;
      button.removeAttribute("aria-busy");
    }
  }

  async function saveRead(keys, user, fridge, opened) {
    try {
      for (let offset = 0; offset < keys.length; offset += 500) {
        if (context().user !== user) return;
        const result = await markRead(fridge, keys.slice(offset, offset + 500));
        if (context().user !== user) return;
        currentNotifications();
        result.readKeys.forEach(key => locallyRead.add(key));
        render();
      }
    } catch {
      if (context().user === user && dialog === opened) {
        opened.querySelector(".notification-status").textContent = "읽음 상태를 저장하지 못했어요. 새로고침을 눌러 다시 시도해 주세요.";
      }
    }
  }

  function show(message = "", save = true) {
    const {user, fridge, name, food, invites, unread} = currentNotifications();
    if (!user) return;
    const foodRows = food.map(item => '<button type="button" class="notification-food" data-notification-ingredient="' + escape(item.id) + '">' +
      '<span><strong>' + escape(item.name) + '</strong><span class="notification-detail">' +
      (item.amount == null ? '수량 미등록' : Math.round(item.amount * 1000) / 1000 + (item.unit || '')) + ' · ' + escape(item.expiry) + '</span></span>' +
      '<span class="notification-food-end"><span class="notification-expiry">' + (item.days === 0 ? '오늘까지' : item.days + '일 남음') + '</span>' +
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="m9 5 7 7-7 7"/></svg></span></button>').join('');
    const inviteRows = invites.map(item => '<div class="notification-invite"><div><strong>' + escape(item.fridgeName) +
      '</strong><p class="notification-detail">' + escape(item.sender) + '님의 초대</p></div><div class="notification-actions">' +
      '<button type="button" data-invite-response="' + escape(item.id) + '" data-response="accept">수락</button>' +
      '<button type="button" data-invite-response="' + escape(item.id) + '" data-response="reject">거절</button></div></div>').join('');
    close(false);
    const opened = document.createElement("dialog");
    dialog = opened;
    opened.className = "notification-dialog";
    opened.setAttribute("aria-labelledby", "notification-title");
    opened.innerHTML = '<h2 id="notification-title">알림</h2>' +
      '<section class="notification-section" aria-labelledby="expiry-notice-heading"><h3 id="expiry-notice-heading">소비기한 임박</h3>' +
      '<p class="notification-note">' + escape(name || '현재 냉장고') + ' · 오늘부터 ' + expiryDays + '일 이내인 재료예요.</p>' +
      (foodRows || '<p class="notification-detail">소비기한이 임박한 재료가 없어요.</p>') +
      '</section><section class="notification-section" aria-labelledby="invite-notice-heading"><h3 id="invite-notice-heading">받은 초대</h3>' +
      (inviteRows || '<p class="notification-detail">받은 초대가 없어요.</p>') + '</section>' +
      '<p class="notification-status" role="status"></p><div class="notification-actions">' +
      '<button type="button" data-notification-close>닫기</button><button type="button" data-notification-refresh>새로고침</button></div>';
    opened.querySelector(".notification-status").textContent = message;
    opened.querySelector("[data-notification-close]").addEventListener("click", () => close());
    const refreshButton = opened.querySelector("[data-notification-refresh]");
    refreshButton.addEventListener("click", () => run(refreshButton, async () => {
      if (await refresh() && dialog === opened) show();
    }));
    opened.addEventListener("cancel", event => {
      event.preventDefault();
      close();
    });
    opened.querySelectorAll("[data-notification-ingredient]").forEach(button => {
      button.addEventListener("click", () => run(button, async () => {
        const current = () => {
          const latest = context();
          return dialog === opened && latest.user === user && latest.fridge === fridge;
        };
        const result = await openIngredient(button.dataset.notificationIngredient, fridge, current);
        if (result === false && current()) {
          const message = "이 재료는 이미 삭제되었거나 남은 수량이 없어요.";
          show(reportError ? "" : message);
          reportError?.(message);
        }
      }));
    });
    if (openInvitation) {
      opened.querySelectorAll("[data-invite-response]").forEach(button => {
        button.addEventListener("click", () => openInvitation(button.dataset.inviteResponse, button.dataset.response));
      });
    }
    document.body.append(opened);
    opened.showModal();
    if (save && fridge) saveRead(unread.map(item => item.notificationKey).filter(Boolean), user, fridge, opened);
  }

  addEventListener("popstate", () => close(false));
  trigger.addEventListener("click", () => run(trigger, async () => {
    if (await refresh()) show();
  }));
  render();
  return {render, close};
}
