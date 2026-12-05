// The fake FLAC check (trueflac): what S.O.K says of a lossless track made
// from a lossy file. The server reads the sound (sok/library/flac_check.py);
// these helpers only write what it found.

import { i18n, t } from "./i18n.svelte";

/** Why a track is a suspect FLAC: its highs cut at cutoff_hz, or the block
 * grid of an encoder named by codec. */
export interface FlacClue {
  clue: "cut" | "grid" | null;
  codec?: string;
  cutoff_hz?: number;
}

/** What the check said of a new track compared with the library. */
export interface FlacVerdict extends Partial<FlacClue> {
  status: "ok" | "suspect" | "unreadable";
}

/** The lossless tracks of a music row: how many, how many not read yet,
 * and the suspect ones. */
export interface FlacSummary {
  tracks: number;
  pending: number;
  suspect: (FlacClue & { path: string })[];
}

/** "highs cut at 16.4 kHz", "MP3 encoder traces". */
export function clueText(clue: Partial<FlacClue>): string {
  if (clue.clue === "grid" && clue.codec) {
    return t("web_flac_grid", "{codec} encoder traces", { codec: clue.codec });
  }
  if (clue.cutoff_hz) {
    const khz = new Intl.NumberFormat(i18n.language, {
      minimumFractionDigits: 1,
      maximumFractionDigits: 1,
    }).format(clue.cutoff_hz / 1000);
    return t("web_flac_cut", "highs cut at {khz} kHz", { khz });
  }
  return "";
}
