"use strict";

window.aimealTheme.bind();

function animateLogoArtwork(intro) {
  const trace = intro.querySelector("#intro-curve-trace");
  const curve = intro.querySelector("#intro-curve");
  const wordmark = intro.querySelector("#intro-wordmark");
  const wordWindow = intro.querySelector("#intro-word-window");
  const dot = intro.querySelector("#intro-dot");
  const length = trace.getTotalLength();
  const between = (start, end, time) => Math.max(0, Math.min(1, (time - start) / (end - start)));
  const easeOut = value => 1 - (1 - value) ** 3;
  const easeInOut = value => value < .5 ? 4 * value ** 3 : 1 - (-2 * value + 2) ** 3 / 2;
  trace.setAttribute("stroke-dasharray", length + " " + length);
  let frame;

  function draw(time) {
    if (time >= 1300) {
      dot.setAttribute("visibility", "hidden");
      curve.removeAttribute("mask");
      curve.style.opacity = "1";
      wordWindow.setAttribute("width", "674");
      wordmark.style.opacity = "1";
      return;
    }
    const entrance = between(0, 360, time);
    const tracing = easeInOut(between(360, 1180, time));
    const merge = between(1130, 1300, time);
    const head = time < 360
      ? { x: -70 + 215 * easeOut(entrance), y: 71 - 83 * Math.sin(Math.PI * entrance) }
      : trace.getPointAtLength(length * tracing);
    dot.setAttribute("cx", head.x);
    dot.setAttribute("cy", head.y);
    dot.setAttribute("r", 8 + entrance * 2 + merge * 2);
    dot.setAttribute("opacity", (1 - merge) * between(0, 100, time));
    trace.setAttribute("stroke-dashoffset", length * (1 - tracing));
    curve.setAttribute("mask", "url(#intro-curve-reveal)");
    curve.style.opacity = between(360, 445, time);
    wordWindow.setAttribute("width", 674 * easeOut(between(440, 1300, time)));
    wordmark.style.opacity = between(440, 775, time);
  }

  const start = performance.now();
  draw(0);
  function tick(now) {
    const time = Math.max(0, now - start);
    draw(time);
    if (time < 1300) frame = requestAnimationFrame(tick);
  }
  frame = requestAnimationFrame(tick);
  return () => cancelAnimationFrame(frame);
}

function isBrandIntroEntry() {
  const navigation = performance.getEntriesByType("navigation")[0]?.type;
  let hasVisited = false;
  try {
    hasVisited = sessionStorage.getItem("aimeal-home-visited") === "1";
    sessionStorage.setItem("aimeal-home-visited", "1");
  } catch {}

  if (navigation === "reload") return true;
  if (navigation === "back_forward" || hasVisited) return false;

  const referrer = document.referrer && new URL(document.referrer);
  return !referrer || referrer.origin !== location.origin || referrer.pathname === "/";
}

const brandIntroEntry = isBrandIntroEntry() && ["", "#home"].includes(location.hash);

function playBrandIntro() {
  if (!brandIntroEntry) return;
  const motion = matchMedia("(prefers-reduced-motion: reduce)");
  if (motion.matches || !["", "#home"].includes(location.hash) || document.visibilityState === "hidden") return;

  const intro = document.querySelector("#brand-intro");
  const logo = intro.querySelector(".intro-logo");
  const paper = intro.querySelector(".intro-paper");
  const homePage = document.querySelector("#home");
  const destination = homePage.querySelector(".logo");
  const target = destination.getBoundingClientRect();
  if (!target.width) return;

  const x = (document.documentElement.clientWidth - target.width) / 2 - target.left;
  const y = (innerHeight - target.height) / 2 - target.top;
  const scale = Math.min(316, innerWidth * .58) / target.width;
  const centered = `translate(${x}px, ${y}px) scale(${scale})`;
  const easeOut = "cubic-bezier(.23, 1, .32, 1)";
  const travel = { delay: 1460, duration: 540, fill: "both", easing: "cubic-bezier(.65, 0, .22, 1)" };
  const revealDelay = travel.delay + travel.duration - 4 * (1000 / 60);
  logo.style.cssText = `left:${target.left}px;top:${target.top}px;width:${target.width}px`;
  intro.hidden = false;
  destination.classList.add("landing-destination");
  const stopArtwork = animateLogoArtwork(intro);

  const animations = [
    logo.animate([
      { transform: centered },
      { transform: "none" }
    ], travel),
    paper.animate([{ opacity: 1 }, { opacity: 0 }], { delay: revealDelay, duration: 180, fill: "both", easing: easeOut }),
    homePage.animate([
      { transform: "translateY(36px)", opacity: 0 },
      { transform: "none", opacity: 1 }
    ], { delay: revealDelay, duration: 240, fill: "both", easing: easeOut })
  ];
  const listeners = new AbortController();
  function finish() {
    if (listeners.signal.aborted) return;
    listeners.abort();
    intro.hidden = true;
    destination.classList.remove("landing-destination");
    stopArtwork();
    animations.forEach(animation => animation.cancel());
  }
  const options = { capture: true, signal: listeners.signal };
  ["pointerdown", "keydown", "wheel", "resize", "popstate", "pagehide"].forEach(event => addEventListener(event, finish, options));
  motion.addEventListener("change", finish, options);
  Promise.allSettled(animations.map(animation => animation.finished)).then(finish);
}
