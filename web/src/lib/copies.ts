// A movie, an episode or a track the library already has (S.O.K Server 1.7): what
// its row and its scene say. The server compares (server/copies.py); these
// helpers only read its answer, as the desktop app writes it.

import type { FlacVerdict } from "./flac";
import type { Row, RowFile } from "./rows";

/** What is known of the quality of a video: ranks, 0 or null unknown; of
 * a track: its format and what its header says. */
export interface Quality {
  resolution: number;
  hdr: boolean | null;
  codec: number;
  source: number;
  /** Where it was read: name, history (its original name) or file. */
  read_from: string;
  /** A track: its extension ("flac"), its family, its bit rate (kbit/s),
   * bit depth and sample rate (Hz); "" or 0 when not read. */
  format?: string;
  lossless?: boolean | null;
  bitrate?: number;
  bits?: number;
  sample_rate?: number;
}

/** A new file against the copy the library has. */
export interface Verdict {
  verdict: "better" | "not_better" | "unsure";
  /** The criterion that decided (resolution, image, codec, source), same,
   * or why it is unsure (unknown_resolution, missing_info; for a lossless
   * track: suspect, or checking while its sound is not read). */
  reason: string;
  new: Quality;
  old: Quality;
  old_path: string;
  /** Where Replace sends the old copy today. */
  trash: string;
  new_size: number | null;
  old_size: number | null;
  /** The subtitles of the old copy kept for the new one. */
  kept_subtitles: string[];
  /** The fake FLAC check of a new lossless track; null when not read. */
  flac?: FlacVerdict | null;
}

export interface Copies {
  state: "better" | "unsure" | "left" | "partial";
  /** What a rename does: replace the copies (the user's answer, else the
   * setting auto_replace for a sure better version). */
  replace: boolean;
  /** The user's answer: Replace (true), keep the old one (false), none. */
  answer: boolean | null;
  /** A verdict per file of the row, null for a file the library lacks. */
  files: (Verdict | null)[];
  /** How many files are better, unsure, not_better and new. */
  pack: Partial<Record<"better" | "unsure" | "not_better" | "new", number>>;
}

const RESOLUTIONS: Record<number, string> = {
  5: "4K",
  4: "1080p",
  3: "720p",
  2: "576p",
  1: "480p",
};
const CODECS: Record<number, string> = { 3: "AV1", 2: "x265", 1: "x264" };
const SOURCES: Record<number, string> = {
  6: "Remux",
  5: "BluRay",
  4: "WEB-DL",
  3: "WEB",
  2: "HDTV",
  1: "DVD",
};

export type Criterion = "resolution" | "image" | "codec" | "source";

/** The quality as the scene writes it; "" for what is unknown. */
export function qualityParts(quality: Quality): Record<Criterion, string> {
  return {
    resolution: RESOLUTIONS[quality.resolution] ?? "",
    image: quality.hdr === null ? "" : quality.hdr ? "HDR" : "SDR",
    codec: CODECS[quality.codec] ?? "",
    source: SOURCES[quality.source] ?? "",
  };
}

/** Whether a verdict is of a track (music) rather than a video. */
export function isTrack(verdict: Verdict): boolean {
  return Boolean(verdict.old.format || verdict.new.format);
}

/** "MP3": the format of a track. */
export function trackFormat(quality: Quality): string {
  return (quality.format ?? "").toUpperCase();
}

/** "1080p → 4K", "MP3 → FLAC": the criterion that decided, old then new. */
export function changeText(verdict: Verdict): string {
  if (isTrack(verdict)) return `${trackFormat(verdict.old)} → ${trackFormat(verdict.new)}`;
  const old = qualityParts(verdict.old);
  const now = qualityParts(verdict.new);
  const reason = (verdict.reason in old ? verdict.reason : "resolution") as Criterion;
  if (old[reason] && now[reason]) return `${old[reason]} → ${now[reason]}`;
  return now[reason] || old[reason];
}

/** The side that wins on a criterion, for the ink of the before / after:
 * "new", "old", "same", or "unknown" when a side does not tell. */
export function winner(verdict: Verdict, criterion: Criterion): "new" | "old" | "same" | "unknown" {
  const rank = (quality: Quality): number | null =>
    criterion === "image"
      ? quality.hdr === null
        ? null
        : Number(quality.hdr)
      : quality[criterion] || null;
  const old = rank(verdict.old);
  const now = rank(verdict.new);
  if (old === null || now === null) return "unknown";
  return now > old ? "new" : now < old ? "old" : "same";
}

/** The word at the right of a row the library has, while it waits:
 * "replace" (to replace), "pick" (to pick), "left"; null otherwise. */
export function copiesStatus(row: Row): "replace" | "pick" | "left" | null {
  const copies = row.copies;
  if (!copies || copies.replace) return null;
  if (copies.state === "better") return "replace";
  if (copies.state === "unsure") return "pick";
  if (copies.state === "left") return "left";
  return null;
}

/** What the second line of a row says, before "was …": a better version
 * (with its change), already there (with the quality it has), a pack. */
export type CopiesLine =
  | { kind: "better"; change: string }
  | { kind: "unknown" }
  | { kind: "same" }
  | { kind: "in"; quality: string }
  | { kind: "there_better" }
  | { kind: "pack" };

export function copiesLine(row: Row): CopiesLine | null {
  const copies = row.copies;
  if (!copies) return null;
  if (row.files.length > 1) {
    // An album whose tracks are all better: one change, as a file.
    const found = copies.files.filter((v): v is Verdict => v !== null);
    const better = found.filter((v) => v.verdict === "better");
    if (better.length && better.length === found.length && isTrack(better[0])) {
      return { kind: "better", change: changeText(better[0]) };
    }
    return { kind: "pack" };
  }
  const verdict = copies.files[0];
  if (!verdict) return null;
  if (verdict.verdict === "better") return { kind: "better", change: changeText(verdict) };
  if (verdict.verdict === "unsure") return { kind: "unknown" };
  if (verdict.reason === "same") return { kind: "same" };
  if (verdict.reason === "format") return { kind: "in", quality: trackFormat(verdict.old) };
  const old = qualityParts(verdict.old).resolution;
  if (verdict.reason === "resolution" && old) return { kind: "in", quality: old };
  return { kind: "there_better" };
}

/** The before / after of a row as a whole: its first better verdict (else
 * its first), with the sizes of all its copies for an album. */
export function rowVerdict(row: Row): Verdict | null {
  const found = (row.copies?.files ?? []).filter((v): v is Verdict => v !== null);
  if (!found.length) return null;
  const shown = found.find((v) => v.verdict === "better") ?? found[0];
  if (found.length === 1) return shown;
  const total = (sizes: (number | null)[]) => sizes.reduce<number>((s, n) => s + (n ?? 0), 0);
  return {
    ...shown,
    old_size: total(found.map((v) => v.old_size)) || null,
    new_size: total(found.map((v) => v.new_size)) || null,
  };
}

/** The files a rename takes now, as the server decides (files_to_sort):
 * with Replace, all but those already there as good (every one when all
 * are); without, the new ones of a partial pack, else none. */
export function filesToSort(row: Row, replace: boolean): RowFile[] {
  const copies = row.copies;
  if (!copies) return row.files;
  const pairs = row.files.map((file, i) => [file, copies.files[i] ?? null] as const);
  if (!replace) {
    return copies.state === "partial" ? pairs.filter(([, v]) => !v).map(([f]) => f) : [];
  }
  if (copies.state === "left") return row.files;
  return pairs.filter(([, v]) => !v || v.verdict !== "not_better").map(([f]) => f);
}
