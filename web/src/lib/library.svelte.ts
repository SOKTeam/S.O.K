// The check of the library (GET /api/library), kept up to date by the
// "library" events of the server.

import { api } from "./api";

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
  phase: "purge" | "read" | "online";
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
