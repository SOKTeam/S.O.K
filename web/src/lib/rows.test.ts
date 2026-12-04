import { describe, expect, it } from "vitest";

import {
  existingFolder,
  episodeCode,
  episodeTitle,
  groupSeries,
  isComic,
  platformOf,
  posterUrl,
  seasonsOf,
  statusOf,
  trackOf,
  volumeCode,
  type FolderMatch,
  type Row,
  type RowFile,
} from "./rows";

describe("posterUrl", () => {
  it("makes an address of a TMDB path", () => {
    expect(posterUrl("/abc.jpg")).toBe("https://image.tmdb.org/t/p/w154/abc.jpg");
  });

  it("keeps the address of another service", () => {
    expect(posterUrl("https://e-cdns-images.dzcdn.net/cover.jpg")).toBe(
      "https://e-cdns-images.dzcdn.net/cover.jpg",
    );
  });

  it("gives null without a poster", () => {
    expect(posterUrl(null)).toBeNull();
  });
});

function file(name: string, newName: string | null = null): RowFile {
  return { path: `/downloads/${name}`, name, new_name: newName, error: null };
}

describe("episodes", () => {
  it("reads the code of an episode from its new name, else its name", () => {
    expect(
      episodeCode(file("bb.mkv", "Breaking Bad/Season 1/Breaking Bad S01E04 Cancer Man.mkv")),
    ).toBe("S01E04");
    expect(episodeCode(file("Breaking Bad 1x04.avi"))).toBe("S01E04");
    expect(episodeCode(file("trailer.mkv"))).toBeNull();
  });

  it("reads the title of an episode from its new name", () => {
    expect(episodeTitle(file("x.mkv", "Dark/Season 1/Dark S01E01 Secrets.mkv"))).toBe("Secrets");
    expect(episodeTitle(file("x.mkv", "The Office/Season 2/The Office S02E01.mkv"))).toBeNull();
  });

  it("lists the seasons of a row", () => {
    const row = {
      files: [file("A.S02E01.mkv"), file("A.S01E03.mkv"), file("A.S02E02.mkv")],
    } as Row;
    expect(seasonsOf(row)).toEqual([1, 2]);
  });
});

describe("trackOf", () => {
  it("reads the number and the title of a track", () => {
    expect(trackOf(file("x.flac", "Daft Punk - Discovery/1 - One More Time.flac"))).toEqual({
      number: "01",
      title: "One More Time",
    });
  });

  it("keeps the name of a track without a number", () => {
    expect(trackOf(file("Queen - Bohemian Rhapsody.mp3"))).toEqual({
      number: null,
      title: "Queen - Bohemian Rhapsody",
    });
  });
});

describe("platformOf", () => {
  it("reads the console of a game from the folder of its new name", () => {
    const row = { files: [file("Chrono Trigger (USA).smc", "Super Nintendo/Chrono Trigger.smc")] };
    expect(platformOf(row as Row)).toBe("Super Nintendo");
    expect(platformOf({ files: [file("x.smc")] } as Row)).toBeNull();
  });
});

function series(extra: Partial<Row>): Row {
  return {
    id: 1,
    media_type: "tv",
    kind: "episode",
    title: "Severance",
    query: null,
    year: null,
    status: "ok",
    selected: 0,
    destination: 0,
    candidates: [],
    files: [],
    episodes_found: null,
    ...extra,
  };
}

const folder = (root: number): FolderMatch => ({
  path: `/tv${root}/Severance`,
  root,
  how: "title",
  source: null,
  title: "Severance",
  seasons: [1],
  episodes: 9,
});

describe("statusOf", () => {
  it("makes a series waiting for its folder a row to pick", () => {
    expect(statusOf(series({ folder_pending: true }))).toBe("ambiguous");
    expect(statusOf(series({ folder_pending: false }))).toBe("ok");
    expect(statusOf(series({ status: "missing" }))).toBe("missing");
  });

  it("makes a video waiting for its track languages a row to pick", () => {
    expect(statusOf(series({ language_pending: true }))).toBe("ambiguous");
  });
});

describe("existingFolder", () => {
  it("gives the folder chosen in the destination of the row", () => {
    const found = { matches: [folder(0), folder(1)], chosen: 1 as const };
    expect(existingFolder(series({ series_folder: found, destination: 1 }))?.root).toBe(1);
    // Another destination picked since: a new folder.
    expect(existingFolder(series({ series_folder: found, destination: 0 }))).toBeNull();
  });

  it("gives null for a new folder or before a choice", () => {
    expect(
      existingFolder(series({ series_folder: { matches: [folder(0)], chosen: "new" } })),
    ).toBeNull();
    expect(
      existingFolder(series({ series_folder: { matches: [folder(0)], chosen: null } })),
    ).toBeNull();
    expect(existingFolder(series({}))).toBeNull();
  });
});

describe("isComic", () => {
  const file = (name: string) => ({ path: `/in/${name}`, name, new_name: null, error: null });

  it("knows a comic by its extension", () => {
    expect(isComic(file("One Piece - T103.CBZ"))).toBe(true);
    expect(isComic(file("Astérix - T38.cbr"))).toBe(true);
    expect(isComic(file("Saga v01.cb7"))).toBe(true);
  });

  it("leaves the books and an empty row", () => {
    expect(isComic(file("Dune.epub"))).toBe(false);
    expect(isComic(file("Blacksad.pdf"))).toBe(false);
    expect(isComic(undefined)).toBe(false);
  });

  it("follows the server for a PDF said to be a comic", () => {
    expect(isComic({ ...file("Blacksad T01.pdf"), comic: true })).toBe(true);
    expect(isComic({ ...file("One Piece - T103.cbz"), comic: false })).toBe(false);
  });
});

function volume(id: number, key: string | null, number: number | null = null): Row {
  return series({
    id,
    media_type: "books",
    kind: "book",
    series: key ? { key, name: key, number, source: "name" } : null,
  });
}

describe("groupSeries", () => {
  it("gathers two volumes or more at the place of the first, in order", () => {
    const items = groupSeries([
      volume(1, "book-dune", 2),
      volume(2, null),
      volume(3, "book-dune", 1),
    ]);

    expect(items.map((item) => item.kind)).toEqual(["series", "row"]);
    const first = items[0];
    expect(first.kind === "series" && first.rows.map((row) => row.id)).toEqual([3, 1]);
  });

  it("leaves a volume alone as a row", () => {
    const items = groupSeries([volume(1, "book-dune", 1), volume(2, "comic-dune", 1)]);

    expect(items.map((item) => item.kind)).toEqual(["row", "row"]);
  });

  it("puts a volume without a number last", () => {
    const items = groupSeries([volume(1, "book-dune"), volume(2, "book-dune", 3)]);

    const first = items[0];
    expect(first.kind === "series" && first.rows.map((row) => row.id)).toEqual([2, 1]);
  });
});

describe("volumeCode", () => {
  it("writes the number of a volume as the desktop app", () => {
    expect(volumeCode(volume(1, "k", 1))).toBe("T01");
    expect(volumeCode(volume(1, "k", 101))).toBe("T101");
    expect(volumeCode(volume(1, "k", 1.5))).toBe("T01.5");
    expect(volumeCode(volume(1, "k"))).toBe("—");
  });
});
