// SPDX-License-Identifier: MPL-2.0
// The site's clips (video[data-clip]): muted, they play by themselves while in sight and
// stop when scrolled away or when their slide is not the one shown. A visitor who asked for
// less motion, or a browser without scripts, sees their poster.
(() => {
  "use strict";
  if (matchMedia("(prefers-reduced-motion: reduce)").matches || !("IntersectionObserver" in window)) return;
  const seen = new IntersectionObserver((entries) => {
    for (const entry of entries) {
      const clip = entry.target;
      if (entry.isIntersecting && !clip.closest(".slide:not(.is-on)")) clip.play().catch(() => {});
      else clip.pause();
    }
  }, { threshold: 0.25 });
  const start = () => document.querySelectorAll("video[data-clip]").forEach((clip) => seen.observe(clip));
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
