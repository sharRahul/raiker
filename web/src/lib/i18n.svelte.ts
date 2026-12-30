/**
 * Interface text that can be translated.
 *
 * The English sentence is the key, so a screen reads normally in source and a
 * missing translation shows English rather than a code. Raiker ships English
 * only: no catalogue is registered here, and Settings offers no language until
 * one is complete. A catalogue is text, never markup.
 */
export type Catalogue = Readonly<Record<string, string>>;

const catalogues: Record<string, Catalogue> = {};
let locale = $state("en");

export function registerCatalogue(language: string, catalogue: Catalogue): void {
  catalogues[language] = catalogue;
}

/** Use a registered language; anything else is English. */
export function setLocale(language: string): void {
  locale = Object.hasOwn(catalogues, language) ? language : "en";
  document.documentElement.lang = locale;
}

/** `t("Hello {name}", { name })` in the current language. */
export function t(text: string, values: Readonly<Record<string, string | number>> = {}): string {
  const translated = catalogues[locale]?.[text] ?? text;
  return translated.replace(/\{(\w+)\}/g, (whole, key: string) => (key in values ? String(values[key]) : whole));
}
