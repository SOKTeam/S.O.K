// The rows of a tab: GET /api/rows, PATCH /api/rows/{id}, POST …/search.

import type { Sheet, Tags } from "./tags";
import { api } from "./api";
import type { Copies } from "./copies";
import type { FlacSummary } from "./flac";
import type { RowStatus } from "./scan.svelte";

export interface Candidate {
  id: string | number | null;
  title: string | null;
  original_title: string | null;
  /** The artist of an album or a track, the authors of a book. */
  by: string | null;
  year: number | null;
  /** A path of TMDB (/abc.jpg) or a full address. */
  poster: string | null;
  overview: string;
  /** Of a book, when its service gives them. */
  publisher?: string | null;
  isbn?: string | null;
  /** A comic read from its own file: no service knows it. */
  from_file?: boolean;
  series?: string | null;
  series_number?: number | null;
  /** Where its series was read: name, comicinfo, epub or folder. */
  series_source?: string | null;
  /** A comic series: the service that found it (S.O.K Server 1.7). */
  service?: "anilist" | "comicvine" | null;
  /** Its kind, when a comic service or ComicInfo.xml says so. */
  comic_kind?: "manga" | "comics" | null;
}

export interface RowFile {
  path: string;
  name: string;
  /** The path under the destination, or null before a match. */
  new_name: string | null;
  /** Why the last rename left the file. */
  error: { code: string; message: string } | null;
  /** Of a video once its tracks are read (S.O.K Server 1.6): the audio and
   * subtitle tracks without a language, and the languages a rename fills
   * in (fill_track_languages). */
  tracks?: TrackLanguages | null;
  /** A comic: a comic archive, or a PDF said to be one (S.O.K Server 1.7). */
  comic?: boolean;
}

export interface TrackLanguages {
  audio: number;
  subtitles: number;
  filled: string[];
}

/** A track without a language of the videos of a row (its kind and place,
 * for all its files), and what S.O.K does with it. */
export interface TrackChoice {
  kind: "audio" | "subtitles";
  /** Its place among the tracks of its kind, from 1. */
  position: number;
  name: string;
  codec: string;
  channels: number | null;
  text: boolean;
  /** In how many of the files read it has no language. */
  missing: number;
  /** What S.O.K guesses, and why (or why not, with no language). */
  language: string | null;
  reason: "name" | "release" | "original" | "text" | "multi" | "several" | "picture" | "unknown";
  /** The language the user gave it. */
  choice: string | null;
}

export interface RowTrackLanguages {
  /** The files read. */
  files: number;
  /** Why nothing can be written: hard links, or an MP4 not converted. */
  blocked: "link" | "convert" | null;
  /** Whether S.O.K writes its guesses (fill_track_languages). */
  auto: boolean;
  /** Whether the user let the row go without the languages it waited for. */
  forced: boolean;
  /** The original language of the result picked. */
  original: string | null;
  tracks: TrackChoice[];
}

export interface Row {
  id: number;
  media_type: string;
  /** movie, episode, album, track, book or game. */
  kind: string;
  /** Of a series or an album. */
  title: string | null;
  query: string | null;
  year: number | null;
  status: RowStatus;
  selected: number | null;
  destination: number;
  candidates: Candidate[];
  files: RowFile[];
  episodes_found: number | null;
  /** The size of its files in bytes, and the quality read from the first
   * file name ("2160p · x265"); absent in the recorded demo. */
  size?: number;
  quality?: string | null;
  /** The folders the series already has in its destinations (S.O.K
   * Server, absent before 1.6), and whether the row waits for a choice. */
  series_folder?: SeriesFolder | null;
  folder_pending?: boolean;
  /** Whether it waits for the languages of its tracks (unsure_languages). */
  language_pending?: boolean;
  /** The tracks without a language of its videos (S.O.K Server 1.6), or
   * null when none was read. */
  track_languages?: RowTrackLanguages | null;
  /** The series a book is a volume of, read at the scan (S.O.K Server
   * 1.7); null for a book of no series and the other kinds. */
  series?: BookSeries | null;
  /** The PDF of a book row: whether its pages are only images, and what
   * the user said it is (S.O.K Server 1.7); null for any other row. */
  pdf?: RowPdf | null;
  /** Whether it waits for the user to say comic or book (a PDF of images). */
  kind_pending?: boolean;
  /** A movie or an episode the library already has (S.O.K Server 1.7):
   * the verdict of each file; null when it has none. */
  copies?: Copies | null;
  /** Whether it waits for Replace (a better or unsure copy) or is left
   * (every file already there as good): never sorted until then. */
  copies_pending?: boolean;
  /** The fake FLAC check of the lossless tracks of a music row; null
   * without any, or with the setting find_suspect_flac off. */
  flac?: FlacSummary | null;
}

export interface RowPdf {
  images_only: boolean;
  choice: "comic" | "book" | null;
}

/** The series of a book: rows of one key share a row in the list. */
export interface BookSeries {
  key: string;
  name: string;
  number: number | null;
  source: string;
  /** Matched with a comic service: the title of the volume, read from its
   * file ("" for none), as the service knows only the series. */
  volume_title?: string;
}

/** What the list of the books shows: a row, or the volumes of a series. */
export type ListItem =
  { kind: "row"; row: Row } | { kind: "series"; key: string; name: string; rows: Row[] };

/** Gather the volumes of a series, two or more of one key, at the place of
 * the first one, in the order of their numbers (as the desktop app); a
 * volume alone stays a row. */
export function groupSeries(rows: Row[]): ListItem[] {
  const members = new Map<string, Row[]>();
  for (const row of rows) {
    const key = row.series?.key;
    if (key) members.set(key, [...(members.get(key) ?? []), row]);
  }
  const placed = new Set<string>();
  const items: ListItem[] = [];
  for (const row of rows) {
    const key = row.series?.key;
    const volumes = key ? (members.get(key) ?? []) : [];
    if (!key || volumes.length < 2) {
      items.push({ kind: "row", row });
    } else if (!placed.has(key)) {
      placed.add(key);
      const order = (one: Row) => one.series?.number ?? Infinity;
      items.push({
        kind: "series",
        key,
        name: row.series?.name ?? "",
        rows: volumes
          .map((one, i) => [one, i] as const)
          .sort(([a, i], [b, j]) => order(a) - order(b) || i - j)
          .map(([one]) => one),
      });
    }
  }
  return items;
}

/** "T01", "T101", "T01.5": the code of a volume; "—" without a number. */
export function volumeCode(row: Row): string {
  const number = row.series?.number;
  if (number == null) return "—";
  const [whole, part] = String(number).split(".");
  return `T${whole.padStart(2, "0")}${part ? `.${part}` : ""}`;
}

/** A folder of the library that already holds a series. */
export interface FolderMatch {
  path: string;
  /** Index of the destination folder that holds it. */
  root: number;
  /** How it was found: by an id, by an earlier rename, by a title. */
  how: "id" | "history" | "title";
  /** The service of the id ("tvdb"), or "nfo" for a tvshow.nfo. */
  source: string | null;
  /** The title its name matched. */
  title: string | null;
  seasons: number[];
  episodes: number;
}

export interface SeriesFolder {
  matches: FolderMatch[];
  /** The match used, "new" for a new folder, null while it waits. */
  chosen: number | "new" | null;
}

/** The status the screens show: a series waiting for the choice of its
 * folder (or a video for its languages or for Replace, a PDF of images for
 * comic or book) is to pick, though its match is Ready. */
export function statusOf(row: Row): RowStatus {
  return row.folder_pending || row.language_pending || row.kind_pending || row.copies_pending
    ? "ambiguous"
    : row.status;
}

/** The existing folder a row goes into, or null for a new one. */
export function existingFolder(row: Row): FolderMatch | null {
  const found = row.series_folder;
  if (!found || typeof found.chosen !== "number") return null;
  const match = found.matches[found.chosen];
  return match && match.root === row.destination ? match : null;
}

/** The result picked for a row, or null. */
export function matchOf(row: Row): Candidate | null {
  return row.selected === null ? null : (row.candidates[row.selected] ?? null);
}

/** The title shown for a row: its match, else what was read from the file. */
export function titleOf(row: Row): string {
  return matchOf(row)?.title ?? row.title ?? row.query ?? row.files[0]?.name ?? "";
}

/** What a rename would write into the tracks of a music row; null when the
 * tags are not written (setting off, hard links) or before a match. */
export async function loadTags(id: number): Promise<Tags | null> {
  return (await api<{ tags: Tags | null }>(`/api/rows/${id}/tags`)).tags;
}

/** What a rename writes into the sheet of a book or a comic; null when
 * the series is not written. */
export async function loadSheet(id: number): Promise<Sheet | null> {
  return (await api<{ sheet: Sheet | null }>(`/api/rows/${id}/sheet`)).sheet;
}

export async function loadRows(mediaType: string): Promise<Row[]> {
  return (await api<{ rows: Row[] }>(`/api/rows?type=${mediaType}`)).rows;
}

export function changeRow(
  id: number,
  change: {
    selected?: number;
    destination?: number;
    folder?: number | "new";
    /** The language of a track for all the files of the row; null gives it
     * back to S.O.K. */
    track_language?: { kind: string; position: number; language: string | null };
    /** True: sorted without the languages it waits for; false: waits again. */
    languages_forced?: boolean;
    /** What the PDF of a book row is; the row is then searched again. */
    pdf_kind?: "comic" | "book";
    /** A movie or an episode the library has: true replaces its copy,
     * false keeps it. */
    replace?: boolean;
  },
): Promise<Row> {
  return api<Row>(`/api/rows/${id}`, { method: "PATCH", body: change });
}

/** Search a row again with the text typed; throws ApiError with
 * {"code", "service"} when a key stops the search. */
export function searchRow(id: number, query: string): Promise<Row> {
  return api<Row>(`/api/rows/${id}/search`, { method: "POST", body: { query } });
}

/** The address of a poster: TMDB gives a path, the other services an address. */
export function posterUrl(poster: string | null): string | null {
  if (!poster) {
    return null;
  }
  return poster.startsWith("/") ? `https://image.tmdb.org/t/p/w154${poster}` : poster;
}

/** A larger poster, for the scene. */
export function bigPosterUrl(poster: string | null): string | null {
  if (!poster) return null;
  return poster.startsWith("/") ? `https://image.tmdb.org/t/p/w500${poster}` : poster;
}

/** "S01E04" of an episode file, read from its new name, else its name. */
export function episodeCode(file: RowFile): string | null {
  for (const text of [file.new_name, file.name]) {
    const name = text?.split("/").pop() ?? "";
    const se = name.match(/S(\d{1,2})E(\d{1,3})/i);
    if (se) return `S${se[1].padStart(2, "0")}E${se[2].padStart(2, "0")}`;
    const x = name.match(/\b(\d{1,2})x(\d{2,3})\b/);
    if (x) return `S${x[1].padStart(2, "0")}E${x[2].padStart(2, "0")}`;
  }
  return null;
}

/** The title of an episode in its new name ("Pilot"), or null. */
export function episodeTitle(file: RowFile): string | null {
  const name =
    file.new_name
      ?.split("/")
      .pop()
      ?.replace(/\.[^.]+$/, "") ?? "";
  const found = name.match(/S\d+E\d+\s+(.+)$/i);
  return found ? found[1] : null;
}

/** The seasons of the episodes of a row, in order. */
export function seasonsOf(row: Row): number[] {
  const seasons = row.files
    .map((file) => episodeCode(file))
    .filter((code): code is string => code !== null)
    .map((code) => Number(code.slice(1, 3)));
  return [...new Set(seasons)].sort((a, b) => a - b);
}

/** The number and title of a track, read from its new name ("01 - One
 * More Time"), else its name. */
export function trackOf(file: RowFile): { number: string | null; title: string } {
  const name = (file.new_name ?? file.name)
    .split("/")
    .pop()!
    .replace(/\.[^.]+$/, "");
  const found = name.match(/^(\d{1,3})\s*[-.]\s*(.+)$/);
  return found
    ? { number: found[1].padStart(2, "0"), title: found[2] }
    : { number: null, title: name };
}

/** A comic or a manga: as the server says (a PDF can be one), else by
 * its extension: CBZ, CBR, CB7. */
export function isComic(file: RowFile | undefined): boolean {
  return file?.comic ?? /\.(cbz|cbr|cb7)$/i.test(file?.name ?? "");
}

/** The format of a file, from its extension: "EPUB", "PDF". */
export function formatOf(file: RowFile): string {
  const found = file.name.match(/\.([a-z0-9]+)$/i);
  return found ? found[1].toUpperCase() : "";
}

/** The console of a game, the first folder of its new name ("Super
 * Nintendo"), or null. */
export function platformOf(row: Row): string | null {
  const parts = row.files[0]?.new_name?.split("/") ?? [];
  return parts.length > 1 ? parts[0] : null;
}
