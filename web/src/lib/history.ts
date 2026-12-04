// The history of the renames, its undo, and the files already processed.

import { api } from "./api";

export interface HistoryFile {
  index: number;
  source: string;
  target: string;
  mode: "move" | "link" | "copy";
  /** Converted to MKV on the way. */
  converted?: boolean;
  /** The track languages written into it, per kind, and why not, if so. */
  languages?: { audio?: string[]; subtitles?: string[] } | null;
  languages_error?: string | null;
  /** The information written into it (its fields), and why not, if so. */
  metadata?: string[] | null;
  metadata_error?: string | null;
  /** The tags written into a music track (its fields), and why not, if so. */
  tags?: string[] | null;
  tags_error?: string | null;
  undone: boolean;
  /** The day the S.O.K trash was emptied of it: it cannot be put back. */
  purged?: string | null;
  /** The new path of the video a subtitle goes with. */
  follows: string | null;
}

export interface Operation {
  id: string;
  date: string;
  kind: string;
  media_type: string;
  undone: boolean;
  partly_undone: boolean;
  /** Made by the automatic sorting. */
  auto: boolean;
  /** The posters its rename kept, up to 3. */
  covers: string[];
  files: HistoryFile[];
  /** A fix of the library check (kind "library"): the empty folders it
   * removed, and whether undoing made them again. */
  removed_folders?: string[];
  folders_back?: boolean;
}

export interface UndoReport {
  restored: string[];
  skipped: { source: string; target: string; reason: "missing" | "occupied" | "failed" }[];
  operation: Operation;
}

export interface ProcessedFile {
  path: string;
  target: string;
  size: number;
  date: string;
  operation: string;
}

export async function loadHistory(): Promise<Operation[]> {
  return (await api<{ operations: Operation[] }>("/api/history")).operations;
}

/** Undo an operation, or one of its files (with its subtitles). */
export function undo(id: string, index?: number): Promise<UndoReport> {
  return api<UndoReport>(`/api/history/${id}/undo`, { method: "POST", body: { index } });
}

export async function loadProcessed(): Promise<ProcessedFile[]> {
  return (await api<{ files: ProcessedFile[] }>("/api/processed")).files;
}

/** The next analysis takes these files again. */
export function forgetProcessed(paths: string[]): Promise<{ forgotten: number }> {
  return api("/api/processed/forget", { method: "POST", body: { paths } });
}
