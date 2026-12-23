// SPDX-License-Identifier: MPL-2.0
// The application cards, NBT Manager's release and the "Updated" date, read from
// catalog.json: the file the phone app's Apps tab reads. Also the hero's screen.
"use strict";

(() => {
  const ROOT = document.documentElement.dataset.root || "";
  const DEFAULT_I18N = {
    locale: "en-US",
    categories: { system: "System", game: "Game", emulator: "Emulator", tool: "Tool" },
    strings: {
      comingSoon: "Coming soon",
      beta: "Beta",
      version: "Version {version}",
      details: "Details",
      groupTools: "Tools and gauges",
      groupGames: "Games and emulators",
      size: "Size",
      released: "Released",
      licence: "Licence",
      packageFile: "Package {version} (.nbt)",
      betaFile: "Beta {version} (.nbt)",
      source: "Source",
      releaseNotes: "Release notes",
      evoNbt: "NBT EVO",
      originalNbt: "NBT",
      originalFile: "NBT {version} (.nbt)",
      entryNav2: "EntryNav2",
      loadFailedBefore: "The list could not be loaded. See ",
      loadFailedOr: " or ",
      loadFailedGithub: "NBTFoundry on GitHub",
      loadFailedAfter: ".",
    },
    apps: {},
  };

  function readI18n() {
    const node = document.getElementById("site-i18n");
    if (!node) return DEFAULT_I18N;
    try {
      const data = JSON.parse(node.textContent);
      return {
        locale: data.locale || DEFAULT_I18N.locale,
        categories: { ...DEFAULT_I18N.categories, ...(data.categories || {}) },
        strings: { ...DEFAULT_I18N.strings, ...(data.strings || {}) },
        apps: data.apps || {},
      };
    } catch {
      return DEFAULT_I18N;
    }
  }

  const I18N = readI18n();

  function fmt(template, version) {
    return String(template).replace(/\{version\}/g, version);
  }

  function el(tag, attrs, ...children) {
    const node = document.createElement(tag);
    for (const [name, value] of Object.entries(attrs || {})) {
      if (value == null) continue;
      if (name === "class") node.className = value;
      else node.setAttribute(name, value);
    }
    for (const child of children) {
      if (child != null) node.append(child);
    }
    return node;
  }

  // Only absolute https links (GitHub releases and repositories).
  function safeUrl(url) {
    return typeof url === "string" && /^https:\/\//.test(url) ? url : null;
  }

  // Only a page of this site, beside this one.
  function sitePage(path) {
    return typeof path === "string" && /^[a-z0-9-]+\.html$/.test(path) ? path : null;
  }

  // Only a picture in this site: icons/ or screens/.
  function sitePicture(path, folder) {
    return typeof path === "string" && new RegExp(`^${folder}/[\\w-]+\\.(png|svg|webp)$`).test(path) ? path : null;
  }

  function sizeText(size) {
    return size >= 1048576 ? `${(size / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(size / 1024))} KB`;
  }

  function dateText(stamp) {
    const date = new Date(stamp);
    if (!stamp || Number.isNaN(date.getTime())) return "";
    return date.toLocaleDateString(I18N.locale, { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });
  }

  // The same hue for an app every time: the first four hex digits of SHA-256(id), mod 360.
  async function hue(id) {
    if (!crypto.subtle) return 210;
    const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(id));
    const bytes = new Uint8Array(digest);
    return ((bytes[0] << 8) | bytes[1]) % 360;
  }

  // The categories the applications fold under; an application whose category the list
  // does not name goes to the first.
  const GROUPS = [
    { label: "groupTools", categories: ["tool", "system"] },
    { label: "groupGames", categories: ["game", "emulator"] },
  ];

  function tile(app, size) {
    const icon = sitePicture(app.icon, "icons");
    const node = el("div", { class: "tile", "aria-hidden": "true" });
    if (icon) {
      node.append(el("img", { src: `${ROOT}${icon}`, alt: "", width: String(size), height: String(size) }));
    } else {
      const words = String(app.name).replace(/-/g, " ").split(/\s+/).filter(Boolean);
      node.textContent = words.slice(0, 2).map((w) => w[0]).join("").toUpperCase();
    }
    return node;
  }

  function link(label, href) {
    const url = safeUrl(href);
    return url ? el("a", { href: url }, label) : null;
  }

  function row(term, value) {
    return value ? el("div", {}, el("dt", {}, term), el("dd", {}, value)) : null;
  }

  // Version, size, date and licence, folded away: the card leads with what the app does.
  // `others`: its newest release for each other head unit it is listed for (OTHER_UNITS).
  function details(app, stable, beta, others) {
    const newest = stable || beta;
    const file = newest && newest.files && newest.files[0];
    const links = el("p", { class: "more-links" });
    if (stable && stable.files[0]) links.append(link(fmt(I18N.strings.packageFile, stable.version), stable.files[0].url) || "");
    if (beta && beta.files[0]) links.append(link(fmt(I18N.strings.betaFile, beta.version), beta.files[0].url) || "");
    // (The EntryNav2 takes NBT EVO's file.)
    for (const { unit, release } of others) {
      if (unit.file && Array.isArray(release.files) && release.files[0]) links.append(link(fmt(I18N.strings[unit.file], release.version), release.files[0].url) || "");
    }
    links.append(link(I18N.strings.source, `https://github.com/${app.repo}`) || "");
    return el("details", { class: "more" },
      el("summary", {}, newest ? fmt(I18N.strings.version, newest.version) : I18N.strings.details),
      el("dl", {},
        file ? row(I18N.strings.size, sizeText(file.size)) : null,
        newest ? row(I18N.strings.released, dateText(newest.date)) : null,
        row(I18N.strings.licence, app.license)),
      links);
  }

  async function card(app, featured, others) {
    const releases = Array.isArray(app.releases) ? app.releases : [];
    const stable = releases.find((r) => !r.prerelease);
    const beta = releases.find((r) => r.prerelease);
    const override = (I18N.apps && I18N.apps[app.id]) || {};
    const title = typeof override.title === "string" && override.title
      ? override.title
      : (typeof app.title === "string" && app.title ? app.title : String(app.name));
    const summary = typeof override.summary === "string" && override.summary ? override.summary : app.summary;

    const kind = el("p", { class: "kind" });
    const category = I18N.categories[app.category] || String(app.category || "");
    kind.append(title === app.name ? category : `${app.name} · ${category}`);
    if (!releases.length) kind.append(" ", el("span", { class: "chip soon" }, I18N.strings.comingSoon));
    else if (!stable) kind.append(" ", el("span", { class: "chip beta" }, I18N.strings.beta));
    // The head units the application runs on, side by side.
    if (releases.length) kind.append(" ", el("span", { class: "chip unit" }, I18N.strings.evoNbt));
    for (const { unit } of others) kind.append(" ", el("span", { class: "chip unit" }, I18N.strings[unit.name]));

    // The catalog names the application's page on this site, when it has one: the card leads there.
    const page = sitePage(app.guide);
    const classes = `${featured ? "card featured-card" : "card"}${page ? " linked" : ""}`;
    // Its place in the page is the card under its category; the featured one is a second view.
    const node = el("article", { class: classes, id: featured ? null : `app-${app.id}` });
    node.style.setProperty("--hue", String(await hue(app.id)));
    if (featured) {
      const cover = sitePicture(app.cover, "screens");
      node.append(el("div", { class: cover ? "cover" : "cover plain", "aria-hidden": "true" },
        cover ? el("img", { src: `${ROOT}${cover}`, alt: "", width: "1280", height: "480", loading: "lazy" }) : tile(app, 72)));
    }
    node.append(el("div", { class: "card-body" },
      el("div", { class: "card-head" }, tile(app, 48),
        el("div", {}, el("h3", {}, page ? el("a", { class: "card-link", href: page }, title) : title), kind)),
      el("p", { class: "summary", title: featured ? null : summary }, summary),
      details(app, stable, beta, others)));
    return node;
  }

  // A link to an application (#app-<id>) opens the category it is folded under.
  function reveal() {
    if (!/^#app-[\w-]+$/.test(location.hash)) return;
    const target = document.getElementById(location.hash.slice(1));
    const group = target && target.closest("details.app-group");
    if (!group) return;
    group.open = true;
    target.scrollIntoView();
  }

  // `unit`: the head unit's name, NBT EVO (catalog.apps) or another (catalog.platforms).
  function managerLine(app, unit) {
    if (!app || !Array.isArray(app.releases) || !app.releases.length) return null;
    const release = app.releases[0];
    const label = el("span", {}, unit ? `${unit}: ` : "NBT Manager ", el("b", {}, release.version));
    if (release.prerelease) label.append(" ", el("span", { class: "chip beta" }, I18N.strings.beta));
    const notes = safeUrl(release.page);
    return el("div", { class: "release" }, label, notes ? el("a", { href: notes }, I18N.strings.releaseNotes) : null);
  }

  function failed(grid) {
    grid.replaceChildren(el("p", { class: "note" }, I18N.strings.loadFailedBefore,
      el("a", { href: `${ROOT}catalog.json` }, "catalog.json"), I18N.strings.loadFailedOr,
      el("a", { href: "https://github.com/NBTFoundry" }, I18N.strings.loadFailedGithub), I18N.strings.loadFailedAfter));
    grid.removeAttribute("aria-busy");
  }

  // The head units beside NBT EVO (catalog.platforms): their names, and their own files' link.
  const OTHER_UNITS = [
    { platform: "qnx6.5-x86", name: "originalNbt", file: "originalFile" },
    { platform: "linux3.12-armv7hf", name: "entryNav2", file: null },
  ];

  async function load() {
    const grid = document.getElementById("app-grid");
    if (!grid) return;
    let catalog;
    try {
      // Pages lets browsers keep the file 10 minutes: an unused query and no-store skip every cache.
      const response = await fetch(`${ROOT}catalog.json?t=${Date.now()}`, { cache: "no-store", headers: { Accept: "application/json" } });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      catalog = await response.json();
      if (!catalog || !Array.isArray(catalog.apps)) throw new Error("no apps");
    } catch (error) {
      console.error("catalog.json:", error);
      failed(grid);
      return;
    }
    const apps = catalog.apps.filter((a) => a && a.id !== "manager");
    const units = OTHER_UNITS.map((unit) => {
      const section = catalog.platforms && catalog.platforms[unit.platform];
      return { unit, apps: section && Array.isArray(section.apps) ? section.apps.filter(Boolean) : [] };
    });
    const othersOf = (a) => units.map(({ unit, apps: listed }) => {
      const twin = listed.find((b) => b.id === a.id);
      return { unit, release: (twin && Array.isArray(twin.releases) && twin.releases[0]) || null };
    }).filter(({ release }) => release);
    // The featured ones first, in the catalog's order; then every application folded under
    // its category, the released ones before those still in beta, then by name, A to Z.
    const shelf = document.getElementById("app-featured");
    const featured = shelf ? apps.filter((a) => a.featured === true) : [];
    const released = (a) => Array.isArray(a.releases) && a.releases.some((r) => !r.prerelease);
    const sorted = [...apps].sort((a, b) => Number(released(b)) - Number(released(a))
      || String(a.name).localeCompare(String(b.name), I18N.locale, { sensitivity: "base", numeric: true }));
    if (shelf) shelf.replaceChildren(...(await Promise.all(featured.map((a) => card(a, true, othersOf(a))))));
    const named = (a) => GROUPS.some((g) => g.categories.includes(a.category));
    const groups = [];
    for (const [at, group] of GROUPS.entries()) {
      const members = sorted.filter((a) => group.categories.includes(a.category) || (at === 0 && !named(a)));
      if (!members.length) continue;
      // Closed, the category shows its applications' icons.
      const icons = el("span", { class: "group-icons", "aria-hidden": "true" });
      for (const app of members) {
        const icon = tile(app, 28);
        icon.style.setProperty("--hue", String(await hue(app.id)));
        icons.append(icon);
      }
      groups.push(el("details", { class: "app-group" },
        el("summary", {},
          el("h3", {}, I18N.strings[group.label]),
          el("span", { class: "group-count" }, String(members.length)),
          icons),
        el("div", { class: "app-grid" }, ...(await Promise.all(members.map((a) => card(a, false, othersOf(a))))))));
    }
    grid.replaceChildren(...groups);
    grid.removeAttribute("aria-busy");
    reveal();
    addEventListener("hashchange", reveal);

    const isManager = (a) => a && a.id === "manager";
    const lines = [managerLine(catalog.apps.find(isManager), I18N.strings.evoNbt),
      ...units.map(({ unit, apps: listed }) => managerLine(listed.find(isManager), I18N.strings[unit.name]))].filter(Boolean);
    const slot = document.getElementById("manager-release");
    if (slot && lines.length) slot.replaceChildren(...lines);
    const generated = document.getElementById("catalog-generated");
    if (generated) generated.textContent = dateText(catalog.generated);
  }

  // A set of slides (the hero's screen, the themes): one at a time, changed by its buttons
  // or every `data-slides` milliseconds.
  function wireDisplay(display) {
    const slides = [...display.querySelectorAll(".slide")];
    const buttons = [...display.querySelectorAll("[data-show]")];
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    let timer = 0;
    const show = (name) => {
      for (const slide of slides) {
        const on = slide.dataset.slide === name;
        slide.classList.toggle("is-on", on);
        // A clip plays from its start while its slide shows (clips.js: and is in sight); it is
        // fetched when its slide first shows.
        const clip = slide.querySelector("video");
        if (clip && !still) {
          if (on && clip.paused) {
            clip.currentTime = 0;
            clip.play().catch(() => {});
          } else if (!on) {
            clip.pause();
          }
        }
      }
      for (const button of buttons) {
        const on = button.dataset.show === name;
        button.classList.toggle("is-on", on);
        button.setAttribute("aria-pressed", String(on));
      }
    };
    const next = () => {
      const at = slides.findIndex((s) => s.classList.contains("is-on"));
      show(slides[(at + 1) % slides.length].dataset.slide);
    };
    for (const button of buttons) {
      button.addEventListener("click", () => {
        clearInterval(timer);
        show(button.dataset.show);
      });
    }
    if (!still && slides.length > 1) timer = setInterval(next, Number(display.dataset.slides) || 9000);
  }

  function start() {
    document.querySelectorAll("[data-slides]").forEach(wireDisplay);
    load();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
