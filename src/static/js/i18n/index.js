// Locale registry: English is imported statically as the fallback; every other
// language under ./locales is loaded on demand via dynamic import() so cold
// page loads only transfer the active locale.
import en from './locales/en.js';
import { LOCALE_CODES } from '../locales.js';
import { normalizeLocale } from '../../localization.js';

export const ALL_LOCALE_LOADERS = Object.freeze({
    en: async () => en,
    de: () => import('./locales/de.js').then((module) => module.default),
    es: () => import('./locales/es.js').then((module) => module.default),
    fr: () => import('./locales/fr.js').then((module) => module.default),
    ja: () => import('./locales/ja.js').then((module) => module.default),
    ru: () => import('./locales/ru.js').then((module) => module.default),
    'zh-CN': () => import('./locales/zh-CN.js').then((module) => module.default),
    'zh-TW': () => import('./locales/zh-TW.js').then((module) => module.default),
});

const loadedTables = new Map([['en', en]]);
const pendingLoads = new Map();

function buildDomainCatalog(tables, domains) {
    return Object.fromEntries(
        domains.flatMap((domain) => tables?.[domain] ?? []),
    );
}

export async function loadLocaleTables(candidate) {
    const code = normalizeLocale(candidate, LOCALE_CODES, 'en');
    if (loadedTables.has(code)) {
        return { code, tables: loadedTables.get(code) };
    }
    if (!pendingLoads.has(code)) {
        const loader = ALL_LOCALE_LOADERS[code];
        const promise = (loader ? loader() : Promise.resolve(en))
            .then((tables) => {
                loadedTables.set(code, tables);
                pendingLoads.delete(code);
                return tables;
            })
            .catch((error) => {
                pendingLoads.delete(code);
                throw error;
            });
        pendingLoads.set(code, promise);
    }
    const tables = await pendingLoads.get(code);
    return { code, tables };
}

export function pageMessages(...domains) {
    const messages = {};
    for (const code of LOCALE_CODES) {
        messages[code] = loadedTables.has(code)
            ? buildDomainCatalog(loadedTables.get(code), domains)
            : {};
    }
    return messages;
}

export async function loadPageMessages(activeLocale, ...domains) {
    const messages = pageMessages(...domains);
    const code = normalizeLocale(activeLocale, LOCALE_CODES, 'en');
    if (code !== 'en') {
        try {
            const { tables } = await loadLocaleTables(code);
            messages[code] = buildDomainCatalog(tables, domains);
        } catch (error) {
            console.warn(`Unable to load locale ${code}; falling back to English`, error);
        }
    }
    return messages;
}

export async function ensureLocaleLoaded(i18n, nextLocale, ...domains) {
    const code = normalizeLocale(nextLocale, i18n.supportedLocales, 'en');
    if (code === 'en' || Object.keys(i18n.messages[code] || {}).length > 0) {
        return code;
    }
    try {
        const { tables } = await loadLocaleTables(code);
        i18n.messages[code] = buildDomainCatalog(tables, domains);
    } catch (error) {
        console.warn(`Unable to load locale ${code}; falling back to English`, error);
    }
    return code;
}

export async function loadAllPageMessages(...domains) {
    await Promise.all(LOCALE_CODES.map((code) => loadLocaleTables(code)));
    return pageMessages(...domains);
}
