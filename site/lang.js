// SPDX-License-Identifier: MPL-2.0
// Language picker controls and a localized switch prompt for non-English visitors on the English site.
"use strict";

(() => {
  const STORAGE_KEY = "nbtfoundry-lang";
  const SUPPORTED = new Set(["en", "fr", "de", "it", "es", "zh", "ja", "cs", "pl", "pt", "ru", "ko", "zh-TW"]);
  const PROMPTS = {
    fr: {
      htmlLang: "fr",
      name: "Français",
      title: "Voir ce site en français ?",
      body: "NBTFoundry est disponible en français.",
      switchLabel: "Passer en français",
      stayLabel: "Rester en anglais",
      closeLabel: "Fermer",
    },
    de: {
      htmlLang: "de",
      name: "Deutsch",
      title: "Diese Website auf Deutsch anzeigen?",
      body: "NBTFoundry ist auf Deutsch verfügbar.",
      switchLabel: "Auf Deutsch wechseln",
      stayLabel: "Auf Englisch bleiben",
      closeLabel: "Schließen",
    },
    it: {
      htmlLang: "it",
      name: "Italiano",
      title: "Visualizzare questo sito in italiano?",
      body: "NBTFoundry è disponibile in italiano.",
      switchLabel: "Passa all’italiano",
      stayLabel: "Resta in inglese",
      closeLabel: "Chiudi",
    },
    es: {
      htmlLang: "es",
      name: "Español",
      title: "¿Ver este sitio en español?",
      body: "NBTFoundry está disponible en español.",
      switchLabel: "Cambiar a español",
      stayLabel: "Seguir en inglés",
      closeLabel: "Cerrar",
    },
    zh: {
      htmlLang: "zh-Hans",
      name: "简体中文",
      title: "用中文浏览本网站？",
      body: "NBTFoundry 提供中文版。",
      switchLabel: "切换为中文",
      stayLabel: "继续使用英文",
      closeLabel: "关闭",
    },
    ja: {
      htmlLang: "ja",
      name: "日本語",
      title: "このサイトを日本語で表示しますか？",
      body: "NBTFoundry は日本語でもご覧いただけます。",
      switchLabel: "日本語に切り替える",
      stayLabel: "英語のままにする",
      closeLabel: "閉じる",
    },
    cs: {
      htmlLang: "cs",
      name: "Čeština",
      title: "Zobrazit tento web v češtině?",
      body: "Web NBTFoundry je k dispozici i v češtině.",
      switchLabel: "Přepnout do češtiny",
      stayLabel: "Zůstat u angličtiny",
      closeLabel: "Zavřít",
    },
    pl: {
      htmlLang: "pl",
      name: "Polski",
      title: "Wyświetlić tę stronę po polsku?",
      body: "Strona NBTFoundry jest dostępna po polsku.",
      switchLabel: "Przejdź na polski",
      stayLabel: "Zostań przy angielskim",
      closeLabel: "Zamknij",
    },
    pt: {
      htmlLang: "pt-PT",
      name: "Português",
      title: "Ver este site em português?",
      body: "O NBTFoundry está disponível em português.",
      switchLabel: "Mudar para português",
      stayLabel: "Continuar em inglês",
      closeLabel: "Fechar",
    },
    ru: {
      htmlLang: "ru",
      name: "Русский",
      title: "Открыть сайт на русском?",
      body: "Сайт NBTFoundry есть и на русском языке.",
      switchLabel: "Перейти на русский",
      stayLabel: "Остаться на английском",
      closeLabel: "Закрыть",
    },
    ko: {
      htmlLang: "ko",
      name: "한국어",
      title: "한국어로 보시겠어요?",
      body: "NBTFoundry는 한국어로도 제공됩니다.",
      switchLabel: "한국어로 보기",
      stayLabel: "영어로 계속 보기",
      closeLabel: "닫기",
    },
    "zh-TW": {
      htmlLang: "zh-Hant",
      name: "繁體中文",
      title: "要以繁體中文瀏覽本網站嗎？",
      body: "NBTFoundry 提供繁體中文版。",
      switchLabel: "切換為繁體中文",
      stayLabel: "繼續使用英文",
      closeLabel: "關閉",
    },
  };

  function readChoice() {
    try {
      return localStorage.getItem(STORAGE_KEY);
    } catch {
      return null;
    }
  }

  function saveChoice(code) {
    try {
      localStorage.setItem(STORAGE_KEY, code);
    } catch {
      // Ignore storage errors (private browsing or blocked storage).
    }
  }

  function preferredLanguage() {
    const raw = Array.isArray(navigator.languages) && navigator.languages.length
      ? navigator.languages
      : [navigator.language];
    for (const tag of raw) {
      const [code, ...rest] = String(tag || "").toLowerCase().split(/[-_]/);
      // Traditional characters: by script, else by region.
      if (code === "zh" && !rest.includes("hans") && ["hant", "tw", "hk", "mo"].some((part) => rest.includes(part))) return "zh-TW";
      if (SUPPORTED.has(code)) return code;
    }
    return "en";
  }

  function el(tag, attrs, ...children) {
    const node = document.createElement(tag);
    for (const [name, value] of Object.entries(attrs || {})) {
      if (value != null) node.setAttribute(name, value);
    }
    for (const child of children) {
      if (child != null) node.append(child);
    }
    return node;
  }

  function wirePicker() {
    const picker = document.querySelector(".lang-picker");
    if (!picker) return;
    document.addEventListener("click", (event) => {
      if (picker.open && !picker.contains(event.target)) picker.open = false;
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && picker.open) {
        picker.open = false;
        const summary = picker.querySelector("summary");
        if (summary) summary.focus();
      }
    });
    picker.querySelectorAll("a[data-lang]").forEach((link) => {
      link.addEventListener("click", () => {
        saveChoice(link.dataset.lang);
        const href = link.getAttribute("href");
        if (location.hash && href && !href.includes("#")) {
          link.setAttribute("href", href + location.hash);
        }
      });
    });
  }

  function showPrompt() {
    if (document.documentElement.dataset.lang !== "en") return;
    if (readChoice() === "en") return;
    const lang = preferredLanguage();
    const prompt = PROMPTS[lang];
    if (!prompt || !document.body) return;

    const target = `${lang}/${document.documentElement.dataset.page || ""}${location.hash || ""}`;
    const closeBtn = el("button", {
      type: "button",
      class: "lang-dialog-close",
      "aria-label": prompt.closeLabel,
    }, "\u00d7");
    const switchLink = el("a", { class: "button primary", href: target }, prompt.switchLabel);
    const stayBtn = el("button", { type: "button", class: "button" }, prompt.stayLabel);

    const dialog = el("dialog", {
      class: "lang-dialog",
      lang: prompt.htmlLang,
      "aria-labelledby": "lang-dialog-title",
    },
      el("div", { class: "lang-dialog-head" },
        el("p", { class: "eyebrow" }, prompt.name),
        closeBtn),
      el("h2", { id: "lang-dialog-title" }, prompt.title),
      el("p", { class: "lang-dialog-body" }, prompt.body),
      el("div", { class: "lang-dialog-actions" }, switchLink, stayBtn));

    const dismiss = () => {
      saveChoice("en");
      if (typeof dialog.close === "function" && dialog.open) dialog.close();
      else dialog.remove();
    };

    switchLink.addEventListener("click", () => saveChoice(lang));
    stayBtn.addEventListener("click", dismiss);
    closeBtn.addEventListener("click", dismiss);
    dialog.addEventListener("close", () => dialog.remove());
    dialog.addEventListener("cancel", (event) => {
      event.preventDefault();
      dismiss();
    });
    dialog.addEventListener("click", (event) => {
      if (event.target === dialog) dismiss();
    });

    document.body.append(dialog);
    if (typeof dialog.showModal === "function") dialog.showModal();
    else dialog.setAttribute("open", "");
  }

  function start() {
    wirePicker();
    showPrompt();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
