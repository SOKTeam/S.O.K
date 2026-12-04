import { describe, expect, it } from "vitest";

import {
  commonFolder,
  shortPath,
  daysAgo,
  dayKey,
  fill,
  fillParts,
  channelsText,
  languageName,
  languageNames,
  parentFolder,
  pickLanguage,
  pluralForm,
  splitName,
} from "./format";

describe("fill", () => {
  it("puts the values in the placeholders", () => {
    expect(fill("Try again in {seconds} s.", { seconds: 30 })).toBe("Try again in 30 s.");
  });

  it("keeps a placeholder without a value", () => {
    expect(fill("{name} API Key required")).toBe("{name} API Key required");
  });
});

describe("pickLanguage", () => {
  const available = ["de", "en", "fr"];

  it("takes the first language S.O.K has", () => {
    expect(pickLanguage(["ja", "fr-CA", "en"], available)).toBe("fr");
  });

  it("gives null when none fits", () => {
    expect(pickLanguage(["ja"], available)).toBeNull();
  });
});

describe("parentFolder", () => {
  it("gives the folder that holds a path", () => {
    expect(parentFolder("/data/movies")).toBe("/data");
    expect(parentFolder("/data/movies/")).toBe("/data");
  });

  it("stops at the root", () => {
    expect(parentFolder("/data")).toBe("/");
  });
});

describe("splitName", () => {
  it("splits the folders from the file", () => {
    expect(splitName("Severance/Season 1/Severance S01E01.mkv")).toEqual({
      folder: "Severance/Season 1",
      name: "Severance S01E01.mkv",
    });
  });

  it("has no folder for a file alone", () => {
    expect(splitName("Dune (2021).mkv")).toEqual({ folder: "", name: "Dune (2021).mkv" });
  });
});

describe("days", () => {
  const today = new Date(2026, 9, 24, 9, 0);

  it("counts the days from midnight to midnight", () => {
    expect(daysAgo(new Date(2026, 9, 24, 23, 59), today)).toBe(0);
    expect(daysAgo(new Date(2026, 9, 23, 23, 59), today)).toBe(1);
    expect(daysAgo(new Date(2026, 8, 30), today)).toBe(24);
  });

  it("keys a date by its day", () => {
    expect(dayKey(new Date(2026, 0, 5, 18))).toBe("2026-01-05");
  });
});

describe("pluralForm", () => {
  it("puts 0 with 1 in French", () => {
    expect(pluralForm("fr", 0)).toBe("one");
    expect(pluralForm("fr", 1)).toBe("one");
    expect(pluralForm("fr", 2)).toBe("other");
  });

  it("has one and other in English", () => {
    expect(pluralForm("en", 1)).toBe("one");
    expect(pluralForm("en", 0)).toBe("other");
  });

  it("has a form for 2 to 4 in Polish and Russian", () => {
    expect(pluralForm("pl", 1)).toBe("one");
    expect(pluralForm("pl", 3)).toBe("few");
    expect(pluralForm("pl", 12)).toBe("many");
    expect(pluralForm("pl", 21)).toBe("many");
    expect(pluralForm("ru", 21)).toBe("one");
    expect(pluralForm("ru", 22)).toBe("few");
    expect(pluralForm("ru", 11)).toBe("many");
  });
});

describe("fillParts", () => {
  it("cuts a text around its values", () => {
    expect(fillParts("Files of {from} go to {to}.", { from: "/dl", to: "/media" })).toEqual([
      { text: "Files of " },
      { text: "/dl", value: "from" },
      { text: " go to " },
      { text: "/media", value: "to" },
      { text: "." },
    ]);
  });

  it("keeps a placeholder without a value as text", () => {
    expect(fillParts("{a} and {b}", { a: "x" })).toEqual([
      { text: "x", value: "a" },
      { text: " and {b}" },
    ]);
  });
});

describe("commonFolder", () => {
  it("gives the folder that holds all the paths", () => {
    expect(commonFolder(["/media/Movies", "/media/Music"])).toBe("/media");
    expect(commonFolder(["/media/Movies"])).toBe("/media/Movies");
    expect(commonFolder(["/a/x", "/b/y"])).toBe("/");
    expect(commonFolder([])).toBe("");
  });
});

describe("languageNames", () => {
  it("names the languages once, in the language of the interface", () => {
    expect(languageNames(["fr", "en", "fr"], "en")).toBe("French and English");
    expect(languageNames(["de"], "fr")).toBe("allemand");
  });

  it("keeps a code it does not know", () => {
    expect(languageNames(["zz"], "en")).toBe("zz");
  });
});

describe("languageName", () => {
  it("names a language, or keeps an unknown code", () => {
    expect(languageName("ja", "fr")).toBe("japonais");
    expect(languageName("zz", "en")).toBe("zz");
  });
});

describe("channelsText", () => {
  it("says the channels as people do", () => {
    expect(channelsText(6)).toBe("5.1");
    expect(channelsText(2)).toBe("2.0");
    expect(channelsText(4)).toBe("4 ch");
    expect(channelsText(null)).toBe("");
  });
});

describe("shortPath", () => {
  it("keeps a short path whole", () => {
    expect(shortPath("/data/music")).toBe("/data/music");
  });

  it("keeps the last folders of a long one", () => {
    expect(shortPath("/mnt/user/data/torrents/complete/music")).toBe(
      "…/data/torrents/complete/music",
    );
  });

  it("keeps the last folder even when it alone is too long", () => {
    const name = "Daft Punk - Random Access Memories (2013) [FLAC 24-96]";
    expect(shortPath(`/music/${name}`)).toBe(`…/${name}`);
  });
});
