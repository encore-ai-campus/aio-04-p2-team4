"use strict";

// A pending confirmation survives a reload. Never automatically repeat a write.
const fridgeRegistration = (() => {
  const memory = new Map();
  let running = null;
  const normalize = items => items.map(item => ({
    name: String(item.name).trim(), amount: Number(item.amount), unit: String(item.unit).trim(),
    ingredient_name: item.ingredient_name ?? null, group: item.group || null,
    expires_on: item.expires_on || null, storage_method: item.storage_method || "refrigerated"
  }));
  async function json(url, options = {}) {
    let response;
    try {response = await fetch(url, {credentials:"same-origin", cache:"no-store", ...options});}
    catch {throw new Error("등록 결과를 확인하지 못했어요. 같은 내용으로 다시 확인해 주세요.");}
    const data = await response.json().catch(() => null);
    if (!response.ok) throw Object.assign(new Error(data?.error?.message ||
      (typeof data?.detail === "string" ? data.detail : `등록 요청을 확인하지 못했어요. (${response.status})`)), {status:response.status});
    if (data === null) throw new Error("등록 응답을 읽지 못했어요. 같은 내용으로 결과를 다시 확인해 주세요.");
    return data;
  }
  async function context() {
    const session = await json("/api/home/session");
    if (!session?.user?.id) throw new Error("로그인 후 등록해 주세요.");
    const fridges = await json("/api/recipes/fridges");
    const visible = document.querySelector("#workspace-bar select")?.value;
    const fridge = fridges.find(item => item.selected) || fridges.find(item => item.id === visible) ||
      (fridges.length === 1 ? fridges[0] : null);
    if (!fridge) throw new Error("등록할 냉장고를 선택한 뒤 다시 확인해 주세요.");
    // The existing picker can display the sole/default fridge before a cookie
    // exists. Bind that visible choice through the existing authorized endpoint.
    if (!fridge.selected) await json("/api/home/active-fridge", {method:"POST",
      headers:{"Content-Type":"application/json"},body:JSON.stringify({fridge_id:fridge.id})});
    return {user:session.user.id, fridge:fridge.id};
  }
  const slot = ctx => "aimeal-direct-register:" + ctx.user + ":" + ctx.fridge;
  function load(ctx) {
    let value = memory.get(slot(ctx));
    try {value = value || JSON.parse(sessionStorage.getItem(slot(ctx)));} catch {}
    return value?.user === ctx.user && value.fridge === ctx.fridge && typeof value.key === "string" &&
      Array.isArray(value.items) && value.items.length ? value : null;
  }
  function save(ctx, value) {
    memory.set(slot(ctx), value);
    try {sessionStorage.setItem(slot(ctx), JSON.stringify(value));} catch {}
  }
  function clear(ctx) {
    memory.delete(slot(ctx));
    try {sessionStorage.removeItem(slot(ctx));} catch {}
  }
  async function pending() {
    const ctx = await context();
    return load(ctx);
  }
  async function send(items) {
    const ctx = await context();
    let operation = load(ctx);
    if (operation && JSON.stringify(operation.items) !== JSON.stringify(items)) {
      throw new Error("이전 등록의 완료 여부를 확인하지 못했어요. 원래 입력 내용으로 결과를 먼저 확인해 주세요.");
    }
    operation = operation || {...ctx, key:crypto.randomUUID(), items, sent:false};
    const wasUncertain = operation.sent;
    save(ctx, operation); // Persist before sending, including navigation mid-request.
    try {
      const fresh = await context();
      if (fresh.user !== ctx.user || fresh.fridge !== ctx.fridge) throw new Error("계정이나 냉장고가 변경됐어요. 원래 등록 화면에서 다시 확인해 주세요.");
      operation.sent = true;save(ctx, operation);
      const single = items.length === 1;
      const result = await json("/api/fridge/items" + (single ? "" : "/batch"), {method:"POST",
        headers:{"Content-Type":"application/json", "Idempotency-Key":operation.key},
        body:JSON.stringify(single ? operation.items[0] : operation.items)});
      const rows = single ? [result] : result;
      if (!Array.isArray(rows) || rows.length !== items.length || rows.some(row => !row?.id || typeof row.name !== "string")) {
        throw new Error("등록 결과를 확인하지 못했어요. 같은 요청으로 다시 확인해 주세요.");
      }
      clear(ctx);
      return rows;
    } catch(error) {
      // An earlier uncertain attempt may already have committed. A later 401
      // must not discard its key and turn a login retry into a fresh insertion.
      if (!wasUncertain && [400,401,403,404,422].includes(error.status)) clear(ctx);
      throw error;
    }
  }
  function register(items) {
    const payload = normalize(items), signature = JSON.stringify(payload);
    if (running) return running.signature === signature ? running.promise : Promise.reject(new Error("진행 중인 등록 결과를 먼저 확인해 주세요."));
    const promise = send(payload).finally(() => {running = null;});
    running = {signature, promise};
    return promise;
  }
  return {register, pending};
})();
