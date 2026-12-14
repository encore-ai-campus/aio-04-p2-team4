"use strict";

// Standalone fridge and recipe pages open the same account conversation as the home chat.
(() => {
  if (new URLSearchParams(location.search).get("chat_embed") === "1") return;

  const fab = document.createElement("button");
  fab.type = "button";
  fab.className = "unified-chat-launcher";
  fab.setAttribute("aria-label", "채팅창 열기");
  fab.setAttribute("aria-expanded", "false");
  fab.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6.5 4h11A2.5 2.5 0 0 1 20 6.5v7a2.5 2.5 0 0 1-2.5 2.5H11l-4.2 3.4c-.5.4-1.3 0-1.3-.6V16A2.5 2.5 0 0 1 4 13.5v-7A2.5 2.5 0 0 1 6.5 4Z"/><path class="dots" d="M8.5 10h.01M12 10h.01M15.5 10h.01"/></svg>';

  const dialog = document.createElement("dialog");
  dialog.className = "unified-chat-dialog";
  dialog.setAttribute("aria-label", "에이밀 채팅");
  dialog.innerHTML = '<header><h2>에이밀 채팅</h2><button type="button" aria-label="채팅창 닫기">닫기</button></header>';
  const frame = document.createElement("iframe");
  frame.title = "에이밀 공통 채팅";
  dialog.append(frame);
  document.body.append(fab, dialog);

  const close = () => dialog.close();
  fab.addEventListener("click", () => {
    if (dialog.open) { close(); return; }
    if (!frame.src) frame.src = "/aimeal/?chat_embed=1#chat";
    dialog.showModal();
  });
  dialog.querySelector("button").addEventListener("click", close);
  dialog.addEventListener("close", () => {
    fab.setAttribute("aria-expanded", "false");
    fab.setAttribute("aria-label", "채팅창 열기");
    fab.focus();
  });
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) close();
  });
  dialog.addEventListener("toggle", () => {
    fab.setAttribute("aria-expanded", String(dialog.open));
    fab.setAttribute("aria-label", dialog.open ? "채팅창 닫기" : "채팅창 열기");
  });

  // Align the bubble with the shared floating menu once that menu is mounted.
  const place = () => {
    const menu = document.querySelector(".aimeal-floating-menu #open-menu, #floating-menu #open-menu");
    const box = menu?.getBoundingClientRect();
    if (!box?.width) return false;
    fab.style.right = `${Math.round(document.documentElement.clientWidth - box.left + 10)}px`;
    fab.style.bottom = `${Math.round(document.documentElement.clientHeight - box.bottom + (box.height - fab.offsetHeight) / 2)}px`;
    return true;
  };
  addEventListener("resize", place);
  let tries = 0;
  const timer = setInterval(() => { if (place() || ++tries > 40) clearInterval(timer); }, 100);
})();
