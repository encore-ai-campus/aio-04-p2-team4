"use strict";

// Only scale the preview shell. The live application always gets a 390x844 viewport.
const mobileApp = document.getElementById('mobile-app');
const phone = document.getElementById('phone');
const space = document.getElementById('phone-space');
function fitMobilePreview() {
  const toolbar = document.querySelector('.preview-toolbar').getBoundingClientRect().height;
  const scale = Math.min(1, Math.max(1, innerWidth - 32) / 414, Math.max(1, innerHeight - toolbar - 36) / 868);
  space.style.width = (414 * scale) + 'px';
  space.style.height = (868 * scale) + 'px';
  phone.style.transform = 'scale(' + scale + ')';
}
addEventListener('resize', fitMobilePreview);
new ResizeObserver(fitMobilePreview).observe(document.querySelector('.preview-toolbar'));
document.getElementById('preview-home').addEventListener('click', () => { mobileApp.src = '/aimeal/'; });
document.getElementById('preview-reload').addEventListener('click', () => {
  // Retain the current menu. An external login page may be cross-origin.
  try { mobileApp.contentWindow.location.reload(); }
  catch { mobileApp.src = '/aimeal/'; }
});
fitMobilePreview();
