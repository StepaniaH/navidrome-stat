import {
    readPreference,
    removePreference,
    writePreference,
} from './js/prefs.js';

export { readPreference, removePreference, writePreference };

const DEFAULT_LOCALE = 'en';
const LANGUAGE_STORAGE_KEY = 'navidrome-language';

export function normalizeLocale(candidate, supportedLocales, fallbackLocale = DEFAULT_LOCALE) {
    const supported = Array.from(supportedLocales || []);
    if (supported.length === 0) return fallbackLocale;

    const value = String(candidate || '').trim();
    const exact = supported.find((locale) => locale === value);
    if (exact) return exact;

    const lower = value.toLowerCase();
    const caseInsensitive = supported.find((locale) => locale.toLowerCase() === lower);
    if (caseInsensitive) return caseInsensitive;

    const language = lower.split('-')[0];
    const languageMatch = supported.find(
        (locale) => locale.toLowerCase().split('-')[0] === language,
    );
    if (languageMatch) return languageMatch;

    return supported.includes(fallbackLocale) ? fallbackLocale : supported[0];
}

export function interpolate(template, values = {}) {
    return String(template).replace(/\{([a-zA-Z0-9_]+)\}/g, (match, key) => {
        if (!Object.prototype.hasOwnProperty.call(values, key)) return match;
        const value = values[key];
        return value === null || value === undefined ? '' : String(value);
    });
}

export function createI18n({
    messages,
    fallbackLocale = DEFAULT_LOCALE,
    storageKey = LANGUAGE_STORAGE_KEY,
    initialLocale,
}) {
    if (!messages || typeof messages !== 'object') {
        throw new TypeError('messages must be an object keyed by locale');
    }

    const supportedLocales = Object.freeze(Object.keys(messages));
    const fallback = normalizeLocale(fallbackLocale, supportedLocales, DEFAULT_LOCALE);
    let locale = normalizeLocale(
        initialLocale || readPreference(storageKey, fallback),
        supportedLocales,
        fallback,
    );
    const listeners = new Set();

    function resolveMessage(key) {
        const localizedMessage = messages[locale] && messages[locale][key];
        if (localizedMessage !== undefined && localizedMessage !== null) {
            return localizedMessage;
        }
        const fallbackMessage = messages[fallback] && messages[fallback][key];
        if (fallbackMessage !== undefined && fallbackMessage !== null) {
            return fallbackMessage;
        }
        return undefined;
    }

    function t(key, values = {}) {
        return interpolate(resolveMessage(key) ?? key, values);
    }

    function translateElement(element) {
        if (element.dataset.i18n) {
            const message = resolveMessage(element.dataset.i18n);
            if (message !== undefined || !String(element.textContent || '').trim()) {
                element.textContent = interpolate(message ?? element.dataset.i18n);
            }
        }
        if (!element.dataset.i18nAttr) return;

        element.dataset.i18nAttr.split(',').forEach((definition) => {
            const separator = definition.indexOf(':');
            if (separator < 1) return;
            const attribute = definition.slice(0, separator).trim();
            const key = definition.slice(separator + 1).trim();
            if (!attribute || !key) return;
            const message = resolveMessage(key);
            if (message !== undefined || !element.getAttribute(attribute)) {
                element.setAttribute(attribute, interpolate(message ?? key));
            }
        });
    }

    function translate(root = document) {
        if (!root) return;
        document.documentElement.lang = locale;
        if (root.nodeType === 1 && (root.dataset.i18n || root.dataset.i18nAttr)) {
            translateElement(root);
        }
        root.querySelectorAll('[data-i18n], [data-i18n-attr]').forEach(translateElement);
    }

    function setLocale(nextLocale, { persist = true, translateDom = true } = {}) {
        const normalized = normalizeLocale(nextLocale, supportedLocales, fallback);
        const changed = normalized !== locale;
        locale = normalized;
        if (persist) writePreference(storageKey, normalized);
        if (translateDom) translate();
        if (changed) listeners.forEach((listener) => listener(normalized));
        return normalized;
    }

    function subscribe(listener) {
        listeners.add(listener);
        return () => listeners.delete(listener);
    }

    function formatNumber(value, options) {
        return new Intl.NumberFormat(locale, options).format(Number(value) || 0);
    }

    function formatDate(value, options) {
        return new Intl.DateTimeFormat(locale, options).format(value);
    }

    return Object.freeze({
        formatDate,
        formatNumber,
        getLocale: () => locale,
        messages,
        setLocale,
        subscribe,
        supportedLocales,
        t,
        translate,
    });
}
