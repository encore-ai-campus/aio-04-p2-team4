"use strict";

(() => {
  const anchor = document.querySelector("[data-notifications-before]");
  if (!anchor || window !== window.top || location.pathname.startsWith("/auth/") ||
      new URLSearchParams(location.search).get("embed") === "1") return;

  const workspace = mountAimealWorkspacePicker(document.querySelector("#workspace-bar"));
  const isProfilePage = anchor.matches('[data-action="account"]');
  const accountControl = isProfilePage ? null : anchor;
  const {select, status:workspaceStatus} = workspace;
  const isRecipePage = location.pathname.startsWith("/api/recipes/page");
  const empty = {user:null, fridge:null, inventory:[], invitations:[]};
  let snapshot = empty;
  let inFlight;
  let accountVersion = 0;

  function renderAccountLabel(nickname) {
    if (!accountControl) return;
    const label = nickname || "로그인";
    accountControl.textContent = label;
    accountControl.title = label;
  }

  async function request(path, options) {
    const response = await fetch(path, {cache:"no-store", ...options});
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw Object.assign(new Error(data.error?.message ||
        (typeof data.detail === "string" ? data.detail : "알림을 불러오지 못했어요.")), {status:response.status});
    }
    return data;
  }

  function fridgeState(fridge) {
    const month = new Date().toLocaleDateString("sv-SE", {timeZone:"Asia/Seoul"}).slice(0, 7);
    return request("/api/home/fridges/" + encodeURIComponent(fridge) + "/state?month=" + month);
  }

  async function listFridges() {
    const fridges = await request("/api/recipes/fridges").catch(() => []);
    return fridges.length ? fridges : (await request("/api/home/fridges")).items;
  }

  select.addEventListener("change", async () => {
    const nextFridge = select.value;
    const version = accountVersion;
    select.disabled = true;
    workspaceStatus.textContent = "";
    try {
      await request("/api/home/active-fridge", {
        method:"POST",
        headers:{"Content-Type":"application/json"},
        body:JSON.stringify({fridge_id:nextFridge})
      });
      if (version !== accountVersion) return;
      try { sessionStorage.setItem("aimeal-fridge", nextFridge); } catch {}
      const url = new URL(location.href);
      if (isRecipePage && url.searchParams.has("fridge_id")) url.searchParams.set("fridge_id", nextFridge);
      // An open receipt belongs to the previous fridge.
      if (url.pathname === "/api/receipt/page") url.searchParams.delete("id");
      if (url.href === location.href) location.reload();
      else location.replace(url);
    } catch {
      if (version !== accountVersion) return;
      select.value = select.dataset.activeFridge;
      workspaceStatus.textContent = "냉장고를 바꾸지 못했어요. 다시 시도해 주세요.";
      select.disabled = false;
    }
  });

  function reset() {
    snapshot = empty;
    renderAccountLabel();
    workspace.hide();
    select.disabled = false;
    center.close(false);
    center.render();
  }

  async function update(version) {
    const {user} = await request("/api/home/session");
    if (version !== accountVersion) return false;
    if (!user) {
      reset();
      return false;
    }
    if (snapshot.user !== user.id) {
      reset();
      snapshot = {...empty, user:user.id};
      center.render();
    }
    renderAccountLabel(user.name);
    const invitationsRequest = request("/api/home/invitations").then(
      data => ({data}), error => ({error})
    );
    const fridges = await listFridges();
    if (version !== accountVersion) return false;
    let preferred;
    try { preferred = sessionStorage.getItem("aimeal-fridge"); } catch {}
    const requested = isRecipePage && new URLSearchParams(location.search).get("fridge_id");
    const fridge = fridges.find(item => String(item.id) === requested) || fridges.find(item => item.selected) ||
      fridges.find(item => String(item.id) === preferred) || fridges[0];
    if (!select.disabled) workspace.render(fridges, fridge);
    const [latest, received] = await Promise.all([
      fridge ? fridgeState(fridge.id) : {inventory:[]}, invitationsRequest
    ]);
    if (version !== accountVersion) return false;
    if (received.error) throw received.error;
    snapshot = {user:user.id, fridge:fridge?.id, name:fridge?.name, inventory:latest.inventory, invitations:received.data.items};
    center.render();
    return true;
  }

  function refresh() {
    if (inFlight) return inFlight;
    const version = accountVersion;
    inFlight = update(version).catch(error => {
      if (version !== accountVersion) return false;
      if (error.status === 401) {
        reset();
        return false;
      }
      throw error;
    }).finally(() => {
      if (version === accountVersion) inFlight = undefined;
    });
    return inFlight;
  }

  const center = mountNotificationCenter({
    anchor,
    context:() => snapshot,
    refresh,
    markRead:(fridge, keys) => request("/api/home/fridges/" + encodeURIComponent(fridge) + "/notifications/read", {
      method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({keys})
    }),
    async openIngredient(id, fridge, current) {
      const latest = await fridgeState(fridge);
      if (!current()) return;
      snapshot = {...snapshot, inventory:latest.inventory};
      center.render();
      if (!latest.inventory.some(item => String(item.id) === id && item.amount > 0)) return false;
      if (location.pathname === "/fridge/" && location.hash === "#fridge") center.close();
      else location.href = "/fridge/";
    },
    openInvitation:() => { location.href = "/api/profile/screen"; }
  });

  const refreshInBackground = () => {
    if (!document.hidden && (!isProfilePage || anchor.hasAttribute("data-profile-ready"))) refresh().catch(() => {});
  };
  refreshInBackground();
  setInterval(() => { if (snapshot.user) refreshInBackground(); }, 30000);
  document.addEventListener("visibilitychange", refreshInBackground);
  addEventListener("pageshow", event => { if (event.persisted) refreshInBackground(); });
  addEventListener("aimeal:auth-changed", () => {
    accountVersion += 1;
    inFlight = undefined;
    reset();
    refreshInBackground();
  });
})();
