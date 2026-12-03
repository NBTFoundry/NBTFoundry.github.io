// SPDX-License-Identifier: MPL-2.0
// The beta page's Android / iPhone tabs. Without this script both show, one after the other.
// The link's #android or #iphone picks one, else the visitor's phone.
(() => {
  const tabs = document.querySelector(".join-tabs");
  const panels = [...document.querySelectorAll(".tab-panel")];
  const buttons = [...tabs.querySelectorAll("[data-show]")];
  const show = (name) => {
    for (const panel of panels) panel.hidden = panel.id !== name;
    for (const button of buttons) {
      const on = button.dataset.show === name;
      button.classList.toggle("is-on", on);
      button.setAttribute("aria-pressed", String(on));
    }
  };
  const fromHash = () => {
    const name = location.hash.slice(1);
    return panels.some((panel) => panel.id === name) ? name : null;
  };
  const agent = navigator.userAgent;
  // iPadOS asks for desktop pages as a Mac with a touch screen.
  const apple = /iPhone|iPad|iPod/.test(agent) || (/Macintosh/.test(agent) && navigator.maxTouchPoints > 1);
  show(fromHash() ?? (apple ? "iphone" : "android"));
  tabs.hidden = false;
  for (const button of buttons) {
    button.addEventListener("click", () => {
      show(button.dataset.show);
      history.replaceState(null, "", `#${button.dataset.show}`);
    });
  }
  addEventListener("hashchange", () => {
    const name = fromHash();
    if (name) show(name);
  });
})();
