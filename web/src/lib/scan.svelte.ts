// The analysis: its summary (GET /api/scans/current), kept up to date by the
// events of the server (GET /api/events).

import { api, openEvents, type Events } from "./api";
import { setRename, setRenameProgress, type Rename } from "./renames.svelte";
import { setLibraryStatus, type LibraryStatus } from "./library.svelte";
import { setWatch, type WatchStatus } from "./watch.svelte";

export type RowStatus = "pending" | "ok" | "ambiguous" | "missing";

export type Counts = Record<RowStatus | "total", number>;

export interface ScanError {
  /** missing_key, key_refused, rate_limited, or failed with a message. */
  code: string;
  service?: string;
  message?: string;
  others?: { code: string; service: string }[];
}

export interface Progress {
  phase: "detect" | "search";
  done: number;
  total: number;
}

export interface Scan {
  id: number;
  status: "running" | "done" | "failed" | "interrupted";
  started: string;
  finished: string | null;
  error: ScanError | null;
  missing_sources: string[];
  /** Files left out: renamed before, unchanged since. */
  processed: number;
  /** Started by the automatic sorting. */
  auto: boolean;
  progress: Progress | null;
}

export interface ToCheck {
  path: string;
  kind: string;
  media_type: string;
  title: string | null;
  reason: string;
}

/** A source folder: the files of it waiting, and whether it is there. */
export interface Source {
  path: string;
  files: number;
  missing: boolean;
}

export interface Summary {
  scan: Scan | null;
  counts: Record<string, Counts>;
  to_check: ToCheck[];
  /** Up to 3 posters of the matches of each media type. */
  covers: Record<string, string[]>;
  sources: Source[];
}

const state = $state<{ summary: Summary | null; changes: number }>({
  summary: null,
  changes: 0,
});

export const analysis = {
  get summary() {
    return state.summary;
  },
  get running() {
    return state.summary?.scan?.status === "running";
  },
  /** Grows at each change of the rows by an analysis: the tabs read them again. */
  get changes() {
    return state.changes;
  },
};

function setSummary(summary: Summary): void {
  state.summary = summary;
  state.changes += 1;
}

export async function refreshSummary(): Promise<void> {
  state.summary = await api<Summary>("/api/scans/current");
}

/** Listen to the events of the server; returns how to stop. The browser
 * reconnects by itself after a cut, and the first event is the summary. */
export function listen(): () => void {
  let closed = false;
  let source: Events | null = null;
  openEvents().then((opened) => {
    source = opened;
    if (closed) {
      source.close();
    } else {
      handle(source);
    }
  });
  return () => {
    closed = true;
    source?.close();
  };
}

/** Keep the state of the interface up to date with the events. */
function handle(source: Events): void {
  source.addEventListener("scan", (event) => {
    const { type: _type, ...summary } = JSON.parse((event as MessageEvent).data);
    setSummary(summary as Summary);
  });
  source.addEventListener("rename", (event) => {
    const { rename } = JSON.parse((event as MessageEvent).data) as { rename: Rename | null };
    setRename(rename);
    if (rename && rename.status !== "running") {
      // The renamed files left their rows.
      refreshSummary()
        .then(() => (state.changes += 1))
        .catch(() => {});
    }
  });
  source.addEventListener("flac", (event) => {
    // The sound of the new FLAC is read (server/flac.py): the rows say
    // which tracks are suspect, and the counts what waits.
    const { running } = JSON.parse((event as MessageEvent).data) as { running: boolean };
    if (!running) {
      refreshSummary()
        .then(() => (state.changes += 1))
        .catch(() => {});
    }
  });
  source.addEventListener("library", (event) => {
    const { type: _type, ...status } = JSON.parse((event as MessageEvent).data);
    setLibraryStatus(status as LibraryStatus);
  });
  source.addEventListener("watch", (event) => {
    const { type: _type, ...status } = JSON.parse((event as MessageEvent).data);
    setWatch(status as WatchStatus);
  });
  source.addEventListener("progress", (event) => {
    const { type: _type, ...progress } = JSON.parse((event as MessageEvent).data);
    if (progress.phase === "rename") {
      setRenameProgress(progress);
      return;
    }
    const scan = state.summary?.scan;
    if (scan) {
      const sorted = scan.progress?.phase !== "search" && progress.phase === "search";
      scan.progress = progress as Progress;
      if (sorted) {
        // The files are sorted: the counts of the rows are known.
        refreshSummary()
          .then(() => (state.changes += 1))
          .catch(() => {});
      }
    }
  });
}

/** Start an analysis; throws ApiError already_running, rename_running or no_sources. */
export async function startScan(): Promise<void> {
  await api("/api/scans", { method: "POST" });
}

/** Give a file to check its type; it joins the rows of that type and is
 * searched. Returns why the search stopped, or null. */
export async function confirmType(path: string, kind: string): Promise<ScanError | null> {
  const { search_error, ...summary } = await api<Summary & { search_error?: ScanError }>(
    "/api/to-check",
    { method: "POST", body: { path, kind } },
  );
  setSummary(summary);
  return search_error ?? null;
}
