import { describe, expect, it } from "vitest";

import { cellText, fieldLabel, type Cell } from "./tags";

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
