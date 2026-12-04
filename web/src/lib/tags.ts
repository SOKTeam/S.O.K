// The tags a rename writes into the tracks of an album (S.O.K Server 1.7):
// GET /api/rows/{id}/tags. The server reads the tracks and plans
// (file_operations/tags_summary.py); these helpers put its cells into words,
// as the desktop app does.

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
