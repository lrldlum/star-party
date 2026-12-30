"use strict";

const policy = require("./policy");

function overlayScript(videoUrl) {
  const src = JSON.stringify(String(videoUrl || ""));
  const timeout = policy.SPLASH_TIMEOUT_MS;
  const fade = policy.SPLASH_FADE_MS;
  return `(() => {
    if (window.__starpartySplashMounted) return;
    window.__starpartySplashMounted = true;
    const FADE_MS = ${fade};
    const TIMEOUT_MS = ${timeout};
    const root = document.createElement("div");
    root.id = "starparty-splash-intro";
    root.setAttribute("data-testid", "splash-intro");
    root.style.cssText = "position:fixed;inset:0;z-index:2147483647;background:#000;opacity:1;transition:opacity " + FADE_MS + "ms ease;cursor:pointer;";
    const video = document.createElement("video");
    video.setAttribute("data-testid", "splash-intro-video");
    video.src = ${src};
    video.muted = true;
    video.defaultMuted = true;
    video.volume = 0;
    video.playsInline = true;
    video.autoplay = true;
    video.controls = false;
    video.setAttribute("playsinline", "");
    video.setAttribute("muted", "");
    video.style.cssText = "position:absolute;inset:0;width:100%;height:100%;object-fit:cover;background:#000;pointer-events:none;";
    const skip = document.createElement("button");
    skip.type = "button";
    skip.setAttribute("data-testid", "splash-intro-skip");
    skip.setAttribute("aria-label", "Skip");
    skip.textContent = "Skip";
    skip.style.cssText = "position:absolute;right:16px;bottom:16px;z-index:2;min-height:28px;padding:0 12px;border-radius:14px;border:1px solid rgba(255,255,255,0.28);background:rgba(0,0,0,0.38);color:rgba(255,255,255,0.88);font:600 12px/28px -apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;cursor:pointer;";
    root.appendChild(video);
    root.appendChild(skip);
    const mount = () => { (document.body || document.documentElement).appendChild(root); };
    if (document.body) mount();
    else document.addEventListener("DOMContentLoaded", mount, { once: true });
    let done = false;
    const finish = (reason) => {
      if (done) return;
      done = true;
      try { video.pause(); } catch (e) {}
      root.style.opacity = "0";
      const notify = () => {
        try { root.remove(); } catch (e) {}
        window.__starpartySplashMounted = false;
        try {
          if (window.starparty && typeof window.starparty.splashDismiss === "function") {
            window.starparty.splashDismiss(reason);
          }
        } catch (e) {}
      };
      setTimeout(notify, FADE_MS);
    };
    root.addEventListener("click", () => finish("skip"));
    skip.addEventListener("click", (event) => { event.stopPropagation(); finish("skip"); });
    video.addEventListener("ended", () => finish("complete"));
    video.addEventListener("error", () => finish("error"));
    const timer = setTimeout(() => finish("timeout"), TIMEOUT_MS);
    const play = video.play();
    if (play && typeof play.catch === "function") play.catch(() => finish("error"));
    video.addEventListener("playing", () => {}, { once: true });
    root.dataset.timeout = String(timer);
  })();`;
}

function homeFadeScript() {
  const fade = policy.SPLASH_FADE_MS;
  return `(() => {
    const fade = document.createElement("div");
    fade.id = "starparty-splash-fade";
    fade.style.cssText = "position:fixed;inset:0;z-index:2147483647;background:#000;opacity:1;transition:opacity ${fade}ms ease;pointer-events:none;";
    const mount = () => { (document.body || document.documentElement).appendChild(fade); };
    if (document.body) mount();
    else document.addEventListener("DOMContentLoaded", mount, { once: true });
    requestAnimationFrame(() => {
      fade.style.opacity = "0";
      setTimeout(() => { try { fade.remove(); } catch (e) {} }, ${fade});
    });
  })();`;
}

module.exports = { overlayScript, homeFadeScript };
