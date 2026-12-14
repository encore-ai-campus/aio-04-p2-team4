"use strict";

window.aimealTheme = (() => {
  const key = "aimeal-theme";
  const root = document.documentElement;
  let toggle;

  function savedTheme() {
    try {
      return localStorage.getItem(key) === "dark" ? "dark" : "light";
    } catch {
      return root.dataset.theme || "light";
    }
  }

  function apply(theme) {
    root.dataset.theme = theme;
    const dark = theme === "dark";
    if (toggle) {
      toggle.setAttribute("aria-pressed", String(dark));
      toggle.title = dark ? "라이트 모드로 변경" : "다크 모드로 변경";
    }
    document.querySelectorAll("img[data-theme-logo]").forEach(logo => {
      const path = logo.dataset.themeLogo || "/aimeal/assets/aimeal_logo";
      const image = path + (dark ? "_dark.svg" : ".svg");
      if (logo.getAttribute("src") !== image) logo.src = image;
    });
  }

  apply(savedTheme());
  addEventListener("storage", event => {
    if (event.key === key || event.key === null) apply(savedTheme());
  });
  addEventListener("pageshow", event => {
    if (event.persisted) apply(savedTheme());
  });

  return {
    bind() {
      toggle = document.querySelector("#theme-toggle");
      apply(root.dataset.theme);
      toggle?.addEventListener("click", () => {
        const theme = root.dataset.theme === "dark" ? "light" : "dark";
        apply(theme);
        try { localStorage.setItem(key, theme); } catch {}
      });
    }
  };
})();
