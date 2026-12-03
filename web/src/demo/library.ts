// The check of the library in the demo of the website: a report of the
// demo folders (the movies, series, albums and books of data.json), and
// the routes of /api/library. Nothing moves on any disk: a fix only adds an
// operation to the history of the demo.

import { ApiError } from "../lib/api";
import type { Operation } from "../lib/history";
import type { Finding, LibrarySummary, Running } from "../lib/library.svelte";

/** What the demo server lends to the library. */
export interface DemoContext {
  publish(type: string, payload: object): void;
  history: Operation[];
  busy(): boolean;
  /** A date as the history writes it, and as the jobs write it. */
  local(date: Date): string;
  utc(date: Date): string;
}

const DAY = 86_400_000;

function finding(
  partial: Omit<Finding, "files" | "folder" | "target" | "ready" | "left"> & Partial<Finding>,
): Finding {
  return { files: [], folder: null, target: null, ready: false, left: false, ...partial };
}

const file = (path: string, size: number) => ({ path, size, mtime: 0 });
const GB = 1_000_000_000;

function startFindings(): Finding[] {
  return [
    finding({
      id: "matrix",
      kind: "duplicate",
      media_type: "movies",
      title: "The Matrix (1999)",
      files: [
        file("/media/Movies 4K/The Matrix (1999)/The Matrix (1999) 2160p.mkv", 58 * GB),
        file("/media/Movies/The Matrix (1999)/The.Matrix.1999.1080p.BluRay.x264.mkv", 12 * GB),
      ],
      details: {
        items: [
          ["/media/Movies 4K/The Matrix (1999)/The Matrix (1999) 2160p.mkv"],
          ["/media/Movies/The Matrix (1999)/The.Matrix.1999.1080p.BluRay.x264.mkv"],
        ],
        keep: 0,
        same_data: false,
        poster: "/dXNAPwY7VrqMAo51EKhhCJfaGb5.jpg",
      },
      ready: true,
    }),
    finding({
      id: "inception",
      kind: "name_format",
      media_type: "movies",
      title: "inception.2010.1080p.bluray.mkv",
      files: [file("/media/Movies/Inception (2010)/inception.2010.1080p.bluray.mkv", 9 * GB)],
      target: "/media/Movies/Inception (2010)/Inception (2010).mkv",
      details: { format: "{title} ({year})", poster: "/xlaY2zyzMfkhk0HSC5VUwzoZPU1.jpg" },
      ready: true,
    }),
    finding({
      id: "breaking",
      kind: "missing_episodes",
      media_type: "tv",
      title: "Breaking Bad (2008)",
      folder: "/media/TV Shows/Breaking Bad (2008)",
      details: {
        seasons: [{ season: 1, source: "tmdb", aired: 7, owned: [1, 2, 3, 4, 7] }],
        missing: [
          { season: 1, episode: 5, title: "Gray Matter", air_date: "2008-02-24" },
          { season: 1, episode: 6, title: "Crazy Handful of Nothin'", air_date: "2008-03-02" },
        ],
        poster: "/anFx9aTOOYqgS3v7x3R84Kz67ly.jpg",
      },
    }),
    finding({
      id: "dark",
      kind: "wrong_season_folder",
      media_type: "tv",
      title: "Dark S02E01 Beginnings and Endings.mkv",
      files: [
        file("/media/TV Shows/Dark (2017)/Season 1/Dark S02E01 Beginnings and Endings.mkv", 2 * GB),
      ],
      target: "/media/TV Shows/Dark (2017)/Season 2/Dark S02E01 Beginnings and Endings.mkv",
      details: { season: 2, folder_season: 1, poster: "/wiiyc3m6HKaQhFBYeuM7ySCNQsG.jpg" },
      ready: true,
    }),
    finding({
      id: "office",
      kind: "unidentified",
      media_type: "tv",
      title: "The Office",
      folder: "/media/TV Shows/The Office",
      details: {
        reason: "several",
        query: "The Office",
        candidates: [
          {
            id: "2316",
            name: "The Office",
            year: 2005,
            overview: "The everyday lives of office employees in Scranton, Pennsylvania.",
            poster: "/7DJKHzAi83BmQrWLrYYOqcoKfhR.jpg",
          },
          {
            id: "2996",
            name: "The Office",
            year: 2001,
            overview: "A mockumentary about life at a paper company in Slough.",
            poster: null,
          },
        ],
      },
    }),
    finding({
      id: "lost",
      kind: "no_media_folder",
      media_type: "tv",
      title: "Season 1",
      folder: "/media/TV Shows/Lost/Season 1",
      files: [
        file("/media/TV Shows/Lost/Season 1/poster.jpg", 412_000),
        file("/media/TV Shows/Lost/Season 1/season.nfo", 2_000),
      ],
      ready: true,
      details: {},
    }),
    finding({
      id: "ram",
      kind: "missing_tracks",
      media_type: "music",
      title: "Daft Punk - Random Access Memories",
      folder: "/media/Music/Daft Punk - Random Access Memories",
      details: {
        total: 13,
        source: "deezer",
        missing: [
          { disc: 1, number: 8, title: "Get Lucky" },
          { disc: 1, number: 12, title: "Doin' It Right" },
        ],
        poster:
          "https://cdn-images.dzcdn.net/images/cover/311bba0fc112d15f72c8b5a65f0456c1/1000x1000-000000-80-0-0.jpg",
      },
    }),
    finding({
      id: "dune",
      kind: "formats",
      media_type: "books",
      title: "Frank Herbert - Dune",
      files: [
        file("/media/Books/Frank Herbert/Frank Herbert - Dune (1965).epub", 1_200_000),
        file("/media/Books/Frank Herbert/Frank Herbert - Dune (1965).pdf", 9_800_000),
      ],
      details: {
        formats: ["EPUB", "PDF"],
        poster: "https://covers.openlibrary.org/b/id/11481354-L.jpg",
      },
    }),
    finding({
      id: "asterix",
      kind: "missing_volumes",
      media_type: "books",
      title: "Astérix",
      folder: "/media/Books/Astérix",
      details: { owned: [1, 2, 5], missing: [3, 4] },
    }),
    finding({
      id: "children",
      kind: "empty_folder",
      media_type: "books",
      title: "Children of Dune",
      folder: "/media/Books/Frank Herbert/Children of Dune",
      ready: true,
      details: {},
    }),
  ];
}

export function createLibrary(context: DemoContext) {
  const checked = new Date(Date.now() - 2 * DAY);
  let findings = startFindings();
  let running: Running | null = null;
  let last = { date: context.utc(checked), finished: context.utc(checked), auto: true };
  let weekly = true;

  const next = () => {
    if (!weekly) return null;
    const date = new Date(new Date(last.date).getTime() + 7 * DAY);
    date.setHours(4, 0, 0, 0);
    return context.local(date).slice(0, 16);
  };

  const COUNTS = {
    movies: 412,
    series: 38,
    episodes: 1630,
    tracks: 5210,
    books: 290,
    comics: 40,
    games: 54,
  };
  const status = () => ({
    running,
    error: null,
    last,
    next: next(),
    counts: { counts: COUNTS, unavailable: [], gone: [], date: last.finished },
  });

  function summary(): LibrarySummary {
    return {
      ...status(),
      report: {
        roots: [
          "/media/Movies",
          "/media/Movies 4K",
          "/media/TV Shows",
          "/media/Music",
          "/media/Books",
          "/media/Games",
        ].map((path) => ({ path, media_types: [], available: true, unreadable: [] })),
        counts: COUNTS,
        findings,
        online: { tv: "done", music: "done" },
        complete: true,
      },
    };
  }

  async function check(): Promise<void> {
    const wait = (ms: number) => new Promise((done) => setTimeout(done, ms));
    running = {
      started: context.utc(new Date()),
      auto: false,
      phase: "purge",
      folder: null,
      folders: 0,
      media_type: null,
      done: 0,
      total: 0,
    };
    context.publish("library", status());
    await wait(500);
    const folders = [
      "/media/Movies",
      "/media/TV Shows/Dark (2017)",
      "/media/Music",
      "/media/Books",
    ];
    for (const [i, folder] of folders.entries()) {
      running = { ...running, phase: "read", folder, folders: (i + 1) * 120 };
      context.publish("library", status());
      await wait(450);
    }
    for (let done = 1; done <= 6; done++) {
      running = { ...running, phase: "online", folder: null, media_type: "tv", done, total: 6 };
      context.publish("library", status());
      await wait(200);
    }
    running = null;
    last = { date: context.utc(new Date()), finished: context.utc(new Date()), auto: false };
    context.publish("library", status());
  }

  function fix(ids: string[], keep: Record<string, number>) {
    const fixed = findings.filter((f) => ids.includes(f.id) && f.ready && !f.left);
    const files = fixed.flatMap((f) => {
      if (f.kind === "duplicate") {
        const kept = keep[f.id] ?? f.details.keep ?? 0;
        return (f.details.items ?? [])
          .filter((_, i) => i !== kept)
          .flat()
          .map((path) => [path, path.replace(/^(\/media\/[^/]+)\//, "$1/.sok-trash/today/")]);
      }
      if (f.kind === "no_media_folder") {
        return f.files.map((one) => [
          one.path,
          one.path.replace(/^(\/media\/[^/]+)\//, "$1/.sok-trash/today/"),
        ]);
      }
      return f.target ? [[f.files[0].path, f.target]] : [];
    });
    const operation: Operation = {
      id: `library-${Date.now()}`,
      date: context.local(new Date()),
      kind: "library",
      media_type: "",
      undone: false,
      partly_undone: false,
      auto: false,
      covers: [],
      files: files.map(([source, target], index) => ({
        index,
        source,
        target,
        mode: "move",
        undone: false,
        follows: null,
      })),
      removed_folders: fixed.filter((f) => f.kind === "empty_folder").map((f) => f.folder!),
      folders_back: false,
    };
    context.history.unshift(operation);
    findings = findings.filter((f) => !fixed.includes(f));
    context.publish("library", status());
    return { fixed: fixed.map((f) => f.id), left: {}, operation: operation.id };
  }

  function choose(id: string, candidate: number | null): string {
    const found = findings.find((f) => f.id === id);
    if (!found) throw new ApiError(404, "unknown_finding");
    if (found.kind !== "unidentified") throw new ApiError(422, "not_unidentified");
    const picked = candidate === null ? null : found.details.candidates?.[candidate];
    findings = findings.filter((f) => f !== found);
    if (picked && picked.year === 2005) {
      findings.push(
        finding({
          id: "office-missing",
          kind: "missing_episodes",
          media_type: "tv",
          title: "The Office",
          folder: found.folder,
          details: {
            seasons: [
              {
                season: 2,
                source: "tmdb",
                aired: 22,
                owned: Array.from({ length: 22 }, (_, i) => i + 1).filter(
                  (n) => n !== 2 && n !== 3,
                ),
              },
            ],
            missing: [
              { season: 2, episode: 2, title: "Sexual Harassment", air_date: "2005-09-27" },
              { season: 2, episode: 3, title: "Office Olympics", air_date: "2005-10-04" },
            ],
            poster: picked.poster ?? undefined,
          },
        }),
      );
      const order = ["movies", "tv", "music", "books", "games"];
      findings.sort((a, b) => order.indexOf(a.media_type) - order.indexOf(b.media_type));
    }
    return "done";
  }

  /** The answer of a route of /api/library, or undefined for another route. */
  return function answer(method: string, path: string, body: Record<string, unknown>) {
    switch (`${method} ${path}`) {
      case "GET /api/library":
        return summary();
      case "POST /api/library/check":
        if (running) throw new ApiError(409, "already_running");
        if (context.busy()) throw new ApiError(409, "scan_running");
        check();
        return status();
      case "POST /api/library/stop":
        if (!running) throw new ApiError(409, "not_running");
        return status();
      case "POST /api/library/fix":
        return fix(body.ids as string[], (body.keep as Record<string, number>) ?? {});
      case "POST /api/library/leave": {
        const one = findings.find((f) => f.id === body.id);
        if (!one) throw new ApiError(404, "unknown_finding");
        one.left = body.left !== false;
        return summary();
      }
      case "POST /api/library/choose": {
        const lookup = choose(String(body.id), (body.candidate as number | null) ?? null);
        return { ...summary(), lookup };
      }
    }
    return undefined;
  };
}

/** The settings of the library in the demo. */
export const LIBRARY_SETTINGS = { library_weekly: true, library_trash_days: 30 };
