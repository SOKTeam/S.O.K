// What a rename writes into the files (S.O.K Server 1.7): the tags of the
// tracks of an album (GET /api/rows/{id}/tags, file_operations/tags_summary.py)
// and the sheet of a book or a comic (GET /api/rows/{id}/sheet,
// file_operations/book_sheets.py). The server reads the files and plans;
// these helpers put its cells into words, as the desktop app does.

import { t } from "./i18n.svelte";

/** One value of the table (see Cell in tags_summary.py). */
export interface Cell {
  kind: "none" | "value" | "count" | "numbers" | "all" | "fixed" | "album_cover" | "ids";
  value: string;
  k: number;
  n: number;
  low: string;
  high: string;
  no_total: boolean;
}

export interface TagRow {
  /** artist, albumartist, album, title, tracknumber, discnumber, date,
   * genre, cover or musicbrainz. */
  field: string;
  was: Cell;
  written: Cell;
  changed: boolean;
}

export interface Tags {
  rows: TagRow[];
  /** The tracks a rename writes into, of total. */
  completed: number;
  total: number;
}

export function countText(k: number, n: number): string {
  return t("tags_count", "{k} of {n}", { k, n });
}

/** A cell in words. */
export function cellText(cell: Cell, field: string): string {
  switch (cell.kind) {
    case "value":
      return cell.value;
    case "count":
      return countText(cell.k, cell.n);
    case "numbers": {
      let text =
        cell.high === cell.low
          ? cell.low
          : t("tags_range", "{a} to {b}", { a: cell.low, b: cell.high });
      if (cell.no_total) text = t("tags_no_total", "{range}, no total", { range: text });
      return text;
    }
    case "all":
      return t("tags_all", "all");
    case "fixed":
      return t("tags_fixed", "{n} fixed", { n: cell.n });
    case "album_cover":
      return t("tags_cover_album", "the album's");
    case "ids":
      return t("tags_ids", "identifiers");
    default:
      return field === "cover" ? t("tags_none", "none") : "—";
  }
}

export function fieldLabel(field: string): string {
  const labels: Record<string, () => string> = {
    artist: () => t("tags_field_artist", "Artist"),
    albumartist: () => t("tags_field_albumartist", "Album artist"),
    album: () => t("tags_field_album", "Album"),
    title: () => t("tags_field_title", "Title"),
    tracknumber: () => t("tags_field_track", "Track"),
    discnumber: () => t("tags_field_disc", "Disc"),
    date: () => t("tags_field_year", "Year"),
    genre: () => t("tags_field_genre", "Genre"),
    cover: () => t("tags_field_cover", "Cover"),
  };
  return labels[field]?.() ?? "MusicBrainz";
}

/** The sheet of a book or a comic (see describe_sheet in book_sheets.py). */
export interface Sheet {
  /** series, number, title, writer, year (an EPUB: series, number). */
  rows: TagRow[];
  /** added, completed, complete; cannot for a CBR, a CB7 or a PDF. */
  state: "added" | "completed" | "complete" | "cannot";
  /** cbz, epub; or the extension of a file that cannot be written. */
  kind: string;
}

export function sheetFieldLabel(field: string): string {
  const labels: Record<string, () => string> = {
    series: () => t("sheet_field_series", "Series"),
    number: () => t("sheet_field_number", "Number"),
    title: () => t("sheet_field_title", "Volume title"),
    writer: () => t("sheet_field_writer", "Author"),
    year: () => t("tags_field_year", "Year"),
  };
  return labels[field]?.() ?? field;
}

/** What a rename does to the sheet: "ComicInfo.xml added". */
export function sheetStateText(sheet: Sheet): string {
  if (sheet.state === "cannot") {
    return t("sheet_cannot_write", "nothing written: S.O.K cannot write into a {format}", {
      format: sheet.kind.toUpperCase(),
    });
  }
  if (sheet.state === "complete") return t("sheet_complete", "already complete");
  if (sheet.kind === "epub") return t("sheet_epub_completed", "book sheet completed");
  if (sheet.state === "added") return t("sheet_cbz_added", "ComicInfo.xml added");
  return t("sheet_cbz_completed", "ComicInfo.xml completed");
}

/** What TagsTable shows: the rows, the title of the column of the files,
 * the label of each field and the last line (label, value, something
 * written). */
export interface Table {
  rows: TagRow[];
  head: string;
  label: (field: string) => string;
  foot: [string, string, boolean];
}

export function tracksTable(tags: Tags): Table {
  return {
    rows: tags.rows,
    head: t("tags_in_tracks", "In the tracks"),
    label: fieldLabel,
    foot: [
      t("tags_completed", "Tracks completed"),
      countText(tags.completed, tags.total),
      tags.completed > 0,
    ],
  };
}

export function sheetTable(sheet: Sheet): Table {
  return {
    rows: sheet.rows,
    head: t("sheet_in_file", "In the file"),
    label: sheetFieldLabel,
    foot: [t("sheet_in_file", "In the file"), sheetStateText(sheet), sheet.state !== "complete"],
  };
}
