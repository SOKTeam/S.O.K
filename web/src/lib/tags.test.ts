import { describe, expect, it } from "vitest";

import {
  cellText,
  fieldLabel,
  sheetFieldLabel,
  sheetStateText,
  sheetTable,
  tracksTable,
  type Cell,
  type Sheet,
} from "./tags";

function cell(part: Partial<Cell>): Cell {
  return { kind: "none", value: "", k: 0, n: 0, low: "", high: "", no_total: false, ...part };
}

describe("cellText", () => {
  it("says nothing with a dash, and none for the cover", () => {
    expect(cellText(cell({}), "album")).toBe("—");
    expect(cellText(cell({}), "cover")).toBe("none");
  });

  it("gives one value, or how many tracks have one", () => {
    expect(cellText(cell({ kind: "value", value: "Daft Punk" }), "artist")).toBe("Daft Punk");
    expect(cellText(cell({ kind: "count", k: 2, n: 3 }), "title")).toBe("2 of 3");
  });

  it("gives the range of the numbers and a missing total", () => {
    const range = cell({ kind: "numbers", low: "1", high: "5", no_total: true });
    expect(cellText(range, "tracknumber")).toBe("1 to 5, no total");
    expect(cellText(cell({ kind: "numbers", low: "1/1", high: "1/1" }), "discnumber")).toBe("1/1");
  });

  it("names what is written", () => {
    expect(cellText(cell({ kind: "fixed", n: 2 }), "title")).toBe("2 fixed");
    expect(cellText(cell({ kind: "album_cover" }), "cover")).toBe("the album's");
    expect(cellText(cell({ kind: "ids" }), "musicbrainz")).toBe("identifiers");
    expect(cellText(cell({ kind: "all" }), "cover")).toBe("all");
  });
});

describe("fieldLabel", () => {
  it("names each field", () => {
    expect(fieldLabel("date")).toBe("Year");
    expect(fieldLabel("musicbrainz")).toBe("MusicBrainz");
  });
});

describe("sheetTable", () => {
  const none: Cell = { kind: "none", value: "", k: 0, n: 0, low: "", high: "", no_total: false };
  const five: Cell = { ...none, kind: "value", value: "5" };
  const sheet = (state: Sheet["state"], kind = "cbz"): Sheet => ({
    rows: [{ field: "number", was: none, written: five, changed: true }],
    state,
    kind,
  });

  it("names the fields of a sheet", () => {
    expect(sheetFieldLabel("series")).toBe("Series");
    expect(sheetFieldLabel("title")).toBe("Volume title");
  });

  it("says what happens to the sheet", () => {
    expect(sheetTable(sheet("added")).foot).toEqual(["In the file", "ComicInfo.xml added", true]);
    expect(sheetStateText(sheet("completed"))).toBe("ComicInfo.xml completed");
    expect(sheetStateText(sheet("completed", "epub"))).toBe("book sheet completed");
    expect(sheetTable(sheet("complete")).foot[2]).toBe(false);
    expect(sheetStateText(sheet("cannot", "cbr"))).toBe(
      "nothing written: S.O.K cannot write into a CBR",
    );
  });

  it("keeps the table of the tracks", () => {
    const table = tracksTable({ rows: [], completed: 2, total: 3 });
    expect(table.head).toBe("In the tracks");
    expect(table.foot).toEqual(["Tracks completed", "2 of 3", true]);
  });
});
