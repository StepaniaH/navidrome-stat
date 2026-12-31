import test from "node:test";
import assert from "node:assert/strict";
import { readdirSync } from "node:fs";

import { LOCALE_CODES } from "../../src/static/js/locales.js";
import {
  ALL_LOCALE_LOADERS,
  loadAllPageMessages,
  pageMessages,
} from "../../src/static/js/i18n/index.js";
import { createI18n } from "../../src/static/localization.js";

const DOMAINS = ["dashboard", "review", "settings"];

const localesDir = new URL("../../src/static/js/i18n/locales/", import.meta.url);
const catalogs = {};
for (const entry of readdirSync(localesDir).filter((name) => name.endsWith(".js")).sort()) {
  const code = entry.replace(/\.js$/, "");
  catalogs[code] = (await import(new URL(entry, localesDir).href)).default;
}

function keySet(locale, entries) {
  const seen = new Set();
  for (const entry of entries) {
    assert.ok(Array.isArray(entry) && entry.length === 2, `${locale}: expected a [key, value] pair`);
    const [key, value] = entry;
    assert.equal(typeof key, "string", `${locale}: message keys must be strings`);
    assert.ok(key.trim().length > 0, `${locale}: message keys must not be empty`);
    assert.equal(typeof value, "string", `${locale}:${key} must be a string`);
    assert.ok(value.trim().length > 0, `${locale}:${key} must not be empty`);
    assert.ok(!seen.has(key), `${locale}: duplicate message key ${key}`);
    seen.add(key);
  }
  return seen;
}

function placeholders(message) {
  return [...new Set([...message.matchAll(/\{([^{}]+)\}/g)].map((match) => match[1]))].sort();
}

test("supported locales, catalog modules, and page registrations match", () => {
  assert.equal(new Set(LOCALE_CODES).size, LOCALE_CODES.length, "duplicate supported locale");
  assert.deepEqual([...LOCALE_CODES].sort(), Object.keys(catalogs).sort());
  assert.deepEqual([...LOCALE_CODES].sort(), Object.keys(ALL_LOCALE_LOADERS).sort());
  assert.deepEqual([...LOCALE_CODES].sort(), Object.keys(pageMessages(...DOMAINS)).sort());
});

for (const domain of DOMAINS) {
  test(`${domain} tables exist in every locale module`, () => {
    for (const [code, module] of Object.entries(catalogs)) {
      assert.ok(Array.isArray(module[domain]), `${code} does not define ${domain}`);
    }
  });

  test(`${domain} translations use English keys and preserve placeholders`, (t) => {
    const sourceKeys = keySet(`en:${domain}`, catalogs.en[domain]);
    const source = new Map(catalogs.en[domain]);
    for (const [code, module] of Object.entries(catalogs)) {
      if (code === "en") continue;
      const keys = keySet(`${code}:${domain}`, module[domain]);
      for (const [key, value] of module[domain]) {
        assert.ok(sourceKeys.has(key), `${code}:${domain}: unknown message key ${key}`);
        assert.deepEqual(
          placeholders(value), placeholders(source.get(key)),
          `${code}:${domain}:${key} must preserve the English placeholders`,
        );
      }
      const missing = [...sourceKeys].filter((key) => !keys.has(key));
      if (missing.length > 0) {
        const sample = missing.slice(0, 8).join(", ");
        t.diagnostic(`${code}:${domain}: ${missing.length} missing translations use English: ${sample}${missing.length > 8 ? ", …" : ""}`);
      }
    }
  });
}

test("English settings cover every supported locale name", () => {
  const keys = keySet("en:settings", catalogs.en.settings);
  for (const locale of LOCALE_CODES) {
    assert.ok(keys.has(`localeName.${locale}`), `en is missing localeName.${locale}`);
  }
  assert.ok(keys.has("locale.native"), "en is missing locale.native");
});

test("no-history guidance follows the configured play threshold", async () => {
  const keys = [
    "history.emptyHint",
    "source.diagnostics.connected_no_plays.description",
  ];
  const messages = await loadAllPageMessages("dashboard", "settings");
  for (const [code, localized] of Object.entries(messages)) {
    for (const key of keys) {
      const message = localized[key] ?? messages.en[key];
      assert.ok(message, `en is missing ${key}`);
      assert.doesNotMatch(message, /\d/, `${code}:${key} must not hard-code a threshold`);
    }
  }
});

test("pageMessages merges requested domains for every locale", async () => {
  const messages = await loadAllPageMessages(...DOMAINS);
  assert.deepEqual(Object.keys(messages).sort(), Object.keys(catalogs).sort());
  for (const [code, module] of Object.entries(catalogs)) {
    const expected = new Set(DOMAINS.flatMap((domain) => module[domain].map(([key]) => key)));
    assert.deepEqual(Object.keys(messages[code]).sort(), [...expected].sort());
  }
});

test("missing translations use English with interpolation and retain the selected locale", async () => {
  const messages = await loadAllPageMessages(...DOMAINS);
  delete messages.ru["source.diagnostics.facts"];
  delete messages.ru["localeName.ru"];
  delete messages.ru["history.emptyHint"];
  delete messages.ru["review.subtitle"];
  const i18n = createI18n({ messages, initialLocale: "ru", fallbackLocale: "en" });

  assert.equal(i18n.t("source.diagnostics.facts", { connections: 2, records: 12 }),
    "2 enabled connections · 12 playback records");
  assert.equal(i18n.t("localeName.ru"), "Russian");
  assert.equal(i18n.t("history.emptyHint"), messages.en["history.emptyHint"]);
  assert.equal(i18n.t("review.subtitle", { year: 2026 }), "2026 listening summary");
  assert.equal(i18n.t("page.heading"), "Настройки");
  assert.equal(i18n.getLocale(), "ru");
});

test("DOM translation preserves authored HTML fallback copy when a stale catalog lacks a new key", () => {
  function makeElement({ text = "", i18nKey = "", i18nAttr = "", attrs = {} } = {}) {
    const attributes = new Map(Object.entries(attrs));
    return {
      nodeType: 1,
      textContent: text,
      dataset: {
        ...(i18nKey ? { i18n: i18nKey } : {}),
        ...(i18nAttr ? { i18nAttr } : {}),
      },
      getAttribute(name) {
        return attributes.has(name) ? attributes.get(name) : null;
      },
      setAttribute(name, value) {
        attributes.set(name, String(value));
      },
      querySelectorAll() {
        return [];
      },
    };
  }

  const knownHeading = makeElement({
    text: "Total Plays",
    i18nKey: "dashboard.totalPlays",
  });
  const missingKeyWithFallback = makeElement({
    text: "Catalog heard",
    i18nKey: "summary.catalogHeard",
    i18nAttr: "aria-label:review.title,title:review.title",
    attrs: { "aria-label": "Listening Review" },
  });
  const missingKeyWithoutFallback = makeElement({
    text: "",
    i18nKey: "summary.emptyPlaceholder",
  });

  const root = {
    nodeType: 1,
    dataset: {},
    querySelectorAll() {
      return [knownHeading, missingKeyWithFallback, missingKeyWithoutFallback];
    },
  };

  const previousDocument = globalThis.document;
  globalThis.document = { documentElement: { lang: "en" } };
  try {
    const i18n = createI18n({
      messages: {
        en: { "dashboard.totalPlays": "Total Plays (EN)" },
      },
      initialLocale: "en",
      fallbackLocale: "en",
    });
    i18n.translate(root);
  } finally {
    if (previousDocument === undefined) {
      delete globalThis.document;
    } else {
      globalThis.document = previousDocument;
    }
  }

  assert.equal(knownHeading.textContent, "Total Plays (EN)");
  assert.equal(missingKeyWithFallback.textContent, "Catalog heard");
  assert.equal(missingKeyWithFallback.getAttribute("aria-label"), "Listening Review");
  assert.equal(missingKeyWithFallback.getAttribute("title"), "review.title");
  assert.equal(missingKeyWithoutFallback.textContent, "summary.emptyPlaceholder");
});

test("confirmation dialogs use real newlines instead of literal escaped \\n sequences across all locales", () => {
  const keys = [
    "privacy.retentionSaveConfirm",
    "privacy.cleanupConfirm",
    "privacy.deleteConfirm",
  ];
  for (const [code, module] of Object.entries(catalogs)) {
    const map = new Map(module.settings);
    for (const key of keys) {
      const value = map.get(key);
      assert.ok(value, `${code}:settings missing ${key}`);
      assert.ok(!value.includes("\\n"), `${code}:settings:${key} contains literal \\\\n escape`);
      assert.ok(value.includes("\n\n"), `${code}:settings:${key} should contain paragraph breaks`);
    }
  }
});

test("all 8 locales have complete parity with English and accurate current chart ARIA labels", () => {
  const staleChartPatterns = [
    /pie chart/i, /饼图/, /圓餅圖/, /円グラフ/, /Kreisdiagramm/i, /Gráfico circular/i, /circulaire/i, /secteurs/i, /Круговая/i,
    /bar chart/i, /柱状图/, /柱狀圖/, /棒グラフ/, /Balkendiagramm/i, /Gráfico de barras/i, /en barres/i, /Гистограмма/i,
  ];
  const checkedAriaKeys = [
    ["dashboard", "aria.clients"],
    ["dashboard", "aria.transcoding"],
    ["dashboard", "aria.hourly"],
    ["review", "review.aria.monthlyChart"],
    ["review", "review.aria.dailyChart"],
  ];
  for (const domain of DOMAINS) {
    const sourceKeys = keySet(`en:${domain}`, catalogs.en[domain]);
    for (const [code, module] of Object.entries(catalogs)) {
      if (code === "en") continue;
      const keys = keySet(`${code}:${domain}`, module[domain]);
      const missing = [...sourceKeys].filter((key) => !keys.has(key));
      assert.deepEqual(missing, [], `${code}:${domain} is missing keys: ${missing.join(", ")}`);
    }
  }
  for (const [code, module] of Object.entries(catalogs)) {
    for (const [domain, key] of checkedAriaKeys) {
      const value = new Map(module[domain]).get(key);
      assert.ok(value, `${code}:${domain} missing ${key}`);
      for (const pattern of staleChartPatterns) {
        if (key === "aria.clients" && /stacked bar|堆叠条|堆疊條|積み上げ|gestapelt|apiladas|empilées|накоплен/i.test(value)) {
          continue;
        }
        assert.doesNotMatch(value, pattern, `${code}:${domain}:${key} has stale chart wording: ${value}`);
      }
    }
  }
});
