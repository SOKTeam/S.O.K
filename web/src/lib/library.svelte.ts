// The check of the library (GET /api/library), kept up to date by the
// "library" events of the server.

import { api } from "./api";
import type { Fact } from "../components/scene/Facts.svelte";
import { i18n, t, tn } from "./i18n.svelte";
import { MEDIA_PAGES } from "./pages";

export type FindingKind =
  | "duplicate"
  | "formats"
  | "name_format"
  | "wrong_season_folder"
  | "empty_folder"
  | "no_media_folder"
  | "missing_episodes"
  | "missing_tracks"
  | "missing_volumes"
  | "suspect_flac"
  | "unidentified"
  | "not_compared";

export interface FindingFile {
  path: string;
  size: number;
  mtime: number;
}

/** A series or an album edition the user can pick for an unidentified
 * finding. */
export interface Candidate {
  id: string;
  /** A series. */
  name?: string;
  year?: number | null;
  overview?: string;
  /** An album edition. */
  title?: string;
  artist?: string;
  tracks?: number;
  source?: string;
  poster?: string | null;
}

export interface MissingEpisode {
  season: number;
  episode: number;
  title: string;
  air_date: string;
}

/** Why a track is a suspect FLAC (trueflac): its highs cut at cutoff_hz,
 * or the block grid of an encoder named by codec. */
export interface FlacClue {
  clue: "cut" | "grid" | null;
  codec?: string;
  cutoff_hz?: number;
}

export interface MissingTrack {
  disc: number;
  number: number;
  title: string;
}

/** What a kind of finding adds (docs/architecture/library-check.md). */
export interface Details {
  poster?: string;
  /** duplicate: the paths of each copy, the copy kept by default. */
  items?: string[][];
  keep?: number | null;
  same_data?: boolean;
  /** duplicate: the copies that are suspect FLAC, by path.
   * suspect_flac: each suspect track of the album. */
  suspect?: Record<string, FlacClue> | (FlacClue & { path: string })[];
  /** suspect_flac: the lossless tracks of the album checked, and the clue
   * the most suspect tracks share. */
  tracks?: number;
  clue?: "cut" | "grid" | null;
  codec?: string;
  cutoff_hz?: number;
  /** formats: "EPUB", "PDF". */
  formats?: string[];
  /** name_format: the format the name should follow. */
  format?: string;
  /** wrong_season_folder. */
  season?: number;
  folder_season?: number;
  /** missing_episodes, missing_tracks, missing_volumes. */
  missing?: MissingEpisode[] | MissingTrack[] | number[];
  seasons?: { season: number; source: string; aired: number; owned: number[] }[];
  total?: number;
  /** missing_tracks: deezer or musicbrainz. */
  source?: string;
  owned?: number[];
  not_compared?: number[];
  tmdb_id?: string;
  /** unidentified: several, unknown, editions, other_tracks. */
  reason?: string;
  query?: string;
  candidates?: Candidate[];
  artist?: string;
  album?: string;
}

export interface Finding {
  id: string;
  kind: FindingKind;
  media_type: string;
  title: string;
  files: FindingFile[];
  folder: string | null;
  target: string | null;
  details: Details;
  /** "Fix" takes it as it is. */
  ready: boolean;
  /** Left as it is by the user. */
  left: boolean;
}

export interface LibraryRoot {
  path: string;
  media_types: string[];
  available: boolean;
  unreadable: string[];
}

export interface LibraryReport {
  roots: LibraryRoot[];
  counts: Record<string, number>;
  findings: Finding[];
  /** By media type: done, quota, offline, no_key, error. */
  online: Record<string, string>;
  complete: boolean;
}

export interface Running {
  started: string;
  auto: boolean;
  phase: "purge" | "read" | "flac" | "online";
  folder: string | null;
  folders: number;
  media_type: string | null;
  done: number;
  total: number;
}

export interface LibraryStatus {
  running: Running | null;
  error: string | null;
  last: { date: string; finished: string; auto: boolean } | null;
  /** The next weekly check, local time of the server. */
  next: string | null;
  /** The last count of the library, for the home page. */
  counts: LibraryCounts | null;
}

/** What the library holds (sok.library.counts). */
export interface LibraryCounts {
  counts: Record<string, number>;
  /** Media types whose destination folder is not there: never zero. */
  unavailable: string[];
  /** Those folders. */
  gone: string[];
  date: string;
}

/** What the library holds, one fact per media type; a media type whose
 * folder is not there reads "unavailable", never zero. */
export function countFacts(counts: Record<string, number>, unavailable: string[] = []): Fact[] {
  const n = (key: string) => new Intl.NumberFormat(i18n.language).format(counts[key] ?? 0);
  const values: Record<string, string> = {
    movies: n("movies"),
    tv: t("web_library_series_episodes", "{series} · {episodes} episodes", {
      series: n("series"),
      episodes: n("episodes"),
    }),
    music: tn("web_library_tracks", counts.tracks ?? 0, "{n} track", "{n} tracks", {
      n: n("tracks"),
    }),
    books: counts.comics
      ? t("web_library_books_comics", "{n} · {comics} comics", {
          n: n("books"),
          comics: n("comics"),
        })
      : n("books"),
    games: n("games"),
  };
  return MEDIA_PAGES.map((page): Fact => {
    const type = page.mediaType!;
    const label = t(page.key, page.english);
    return unavailable.includes(type)
      ? { label, value: t("web_library_unavailable", "unavailable"), tone: "faint" }
      : { label, value: values[type] ?? "" };
  });
}

/** "today at 14:21", "on 3 Dec at 04:00". */
export function checkedWhen(value: string): string {
  const date = new Date(value);
  const time = new Intl.DateTimeFormat(i18n.language, { timeStyle: "short" }).format(date);
  if (date.toDateString() === new Date().toDateString()) {
    return t("web_library_today_at", "today at {time}", { time });
  }
  const day = new Intl.DateTimeFormat(i18n.language, { day: "numeric", month: "short" }).format(
    date,
  );
  return t("web_library_on_at", "on {day} at {time}", { day, time });
}

export interface LibrarySummary extends LibraryStatus {
  report: LibraryReport | null;
}

export interface FixResult {
  fixed: string[];
  left: Record<string, string>;
  operation: string | null;
}

const state = $state<{ summary: LibrarySummary | null }>({ summary: null });

export const library = {
  get summary() {
    return state.summary;
  },
  get running() {
    return state.summary?.running ?? null;
  },
};

export async function loadLibrary(): Promise<void> {
  state.summary = await api<LibrarySummary>("/api/library");
}

/** A "library" event: the status changed; the report is read again when a
 * check ends. */
export function setLibraryStatus(status: LibraryStatus): void {
  const ended = state.summary?.running && !status.running;
  if (state.summary) {
    state.summary = { ...state.summary, ...status };
  }
  if (ended || !state.summary) loadLibrary().catch(() => {});
}

/** Start a check; throws ApiError already_running, scan_running,
 * rename_running or no_destination. */
export async function startCheck(): Promise<void> {
  const status = await api<LibraryStatus>("/api/library/check", { method: "POST" });
  setLibraryStatus(status);
}

export async function stopCheck(): Promise<void> {
  await api("/api/library/stop", { method: "POST" });
}

/** Fix findings, as one operation of the history. */
export async function fixFindings(ids: string[], keep: Record<string, number>): Promise<FixResult> {
  const result = await api<FixResult>("/api/library/fix", {
    method: "POST",
    body: { ids, keep },
  });
  await loadLibrary();
  return result;
}

/** Leave a finding as it is, or show it again. */
export async function leaveFinding(id: string, left = true): Promise<void> {
  state.summary = await api<LibrarySummary>("/api/library/leave", {
    method: "POST",
    body: { id, left },
  });
}

/** Which series or album a finding is (null: none of these); looked up at
 * once. Returns whether the lookup happened: done, no_key, quota… */
export async function chooseIdentity(id: string, candidate: number | null): Promise<string> {
  const { lookup, ...summary } = await api<LibrarySummary & { lookup: string }>(
    "/api/library/choose",
    { method: "POST", body: { id, candidate } },
  );
  state.summary = summary;
  return lookup;
}
