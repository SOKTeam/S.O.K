// Pure helpers, tested without a browser.

/** Put the values in the {placeholders} of a text: "{n} files". */
export function fill(text: string, values: Record<string, string | number> = {}): string {
  return text.replace(/\{(\w+)\}/g, (whole, name: string) =>
    name in values ? String(values[name]) : whole,
  );
}

/** The language of the browser that S.O.K has, else null: "fr-CA" → "fr". */
export function pickLanguage(
  wanted: readonly string[],
  available: readonly string[],
): string | null {
  for (const tag of wanted) {
    const code = tag.toLowerCase().split("-")[0];
    if (available.includes(code)) {
      return code;
    }
  }
  return null;
}

/** The name of a language in a language: ("ja", "fr") → "japonais". A
 * code the browser does not know stays as it is. */
export function languageName(code: string, language: string): string {
  try {
    return new Intl.DisplayNames([language], { type: "language" }).of(code) ?? code;
  } catch {
    return code;
  }
}

/** The channels of a sound as people say them: 6 → "5.1", 2 → "2.0". */
export function channelsText(channels: number | null): string {
  if (!channels) return "";
  const named: Record<number, string> = {
    1: "1.0",
    2: "2.0",
    3: "2.1",
    6: "5.1",
    7: "6.1",
    8: "7.1",
  };
  return named[channels] ?? `${channels} ch`;
}

/** The names of languages in a language, without repeats: ["fr", "pt-BR"]
 * → "French, Brazilian Portuguese". A code the browser does not know stays
 * as it is. */
export function languageNames(codes: readonly string[], language: string): string {
  let names: Intl.DisplayNames | null = null;
  try {
    names = new Intl.DisplayNames([language], { type: "language" });
  } catch {
    names = null;
  }
  const words = [...new Set(codes)].map((code) => {
    try {
      return names?.of(code) ?? code;
    } catch {
      return code;
    }
  });
  return new Intl.ListFormat(language, { type: "conjunction" }).format(words);
}

/** The folder that holds a path: "/data/movies" → "/data", "/data" → "/". */
export function parentFolder(path: string): string {
  return path.replace(/\/[^/]+\/?$/, "") || "/";
}

/** A new name split into its folders and its file: "Show/Season 1/x.mkv" →
 * { folder: "Show/Season 1", name: "x.mkv" }. */
export function splitName(path: string): { folder: string; name: string } {
  const cut = path.lastIndexOf("/");
  return cut < 0
    ? { folder: "", name: path }
    : { folder: path.slice(0, cut), name: path.slice(cut + 1) };
}

/** The day of a date, as a key to group by: "2026-10-24". */
export function dayKey(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

/** Whole days from a day to today: 0 today, 1 yesterday. */
export function daysAgo(date: Date, today: Date): number {
  const start = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  return Math.round((start(today) - start(date)) / 86_400_000);
}

/**
 * The plural form of a number in a language: "one", "few", "many" or
 * "other", after the CLDR rules of the eight languages (as plural_form of the
 * desktop app): French puts 0 with 1; Polish and Russian have a form for 2
 * to 4.
 */
export function pluralForm(language: string, count: number): "one" | "few" | "many" | "other" {
  const n = Math.abs(count);
  if (language === "fr") return n === 0 || n === 1 ? "one" : "other";
  if (language === "pl" || language === "ru") {
    if (language === "ru" && n % 10 === 1 && n % 100 !== 11) return "one";
    if (language === "pl" && n === 1) return "one";
    if ([2, 3, 4].includes(n % 10) && ![12, 13, 14].includes(n % 100)) return "few";
    return "many";
  }
  return n === 1 ? "one" : "other";
}

/** A text cut around the values of its {placeholders}, to style them: "Files
 * of {from} go to {to}." → [{text: "Files of "}, {text: "/dl", value: "from"}…]. */
export function fillParts(
  text: string,
  values: Record<string, string>,
): { text: string; value?: string }[] {
  const parts: { text: string; value?: string }[] = [];
  let last = 0;
  for (const match of text.matchAll(/\{(\w+)\}/g)) {
    const name = match[1];
    if (!(name in values)) continue;
    if (match.index > last) parts.push({ text: text.slice(last, match.index) });
    parts.push({ text: values[name], value: name });
    last = match.index + match[0].length;
  }
  if (last < text.length) parts.push({ text: text.slice(last) });
  return parts;
}

/** The deepest folder that holds all the paths: "/media" for
 * "/media/Movies" and "/media/Music"; the path itself when alone. */
export function commonFolder(paths: string[]): string {
  if (!paths.length) return "";
  const split = paths.map((path) => path.split("/").filter(Boolean));
  const common: string[] = [];
  for (let i = 0; split.every((parts) => i < parts.length && parts[i] === split[0][i]); i++) {
    common.push(split[0][i]);
  }
  return "/" + common.join("/");
}

/** A path shortened when too long, as the desktop app does: it keeps its
 * last folders, "…/torrents/complete/music". */
export function shortPath(path: string, limit = 32): string {
  if (path.length <= limit) return path;
  const parts = path.split("/").filter(Boolean);
  let tail = "";
  for (let i = parts.length - 1; i >= 0; i--) {
    const candidate = tail ? `${parts[i]}/${tail}` : parts[i];
    if (candidate.length + 2 > limit) break;
    tail = candidate;
  }
  return `…/${tail || parts[parts.length - 1] || path}`;
}
