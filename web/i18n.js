// Interface text: English in the code, Dutch from the catalogue i18n/nl.json.
// The language is the one saved on the server (Settings), else the browser's.
const i18n = (() => {
  let lang = navigator.language.toLowerCase().startsWith("nl") ? "nl" : "en";
  let nl = {};
  const ready = fetch("/i18n/nl.json")
    .then((r) => (r.ok ? r.json() : {}))
    .then((catalogue) => { nl = catalogue; })
    .catch(() => {});
  return {
    ready,
    get lang() { return lang; },
    set lang(value) { lang = value === "nl" ? "nl" : "en"; },
    get dutch() { return lang === "nl"; },
    dutchFor(en) { return Object.hasOwn(nl, en) ? nl[en] : en; },
  };
})();
// t("Connect {name}", { name }) looks the English text up and fills in the values.
function t(en, values) {
  const text = i18n.dutch ? i18n.dutchFor(en) : en;
  return values ? text.replace(/\{(\w+)\}/g, (all, key) => (key in values ? String(values[key]) : all)) : text;
}
