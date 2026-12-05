<script lang="ts">
  // The screen of a media type (Movies first): what waits on the left, with
  // its filters and the selection; on the right the scene of the open row,
  // the results to pick, the covers chosen, or the end of a rename.
  import { onMount, untrack } from "svelte";

  import Split from "../components/layout/Split.svelte";
  import { longpress } from "../lib/longpress";
  import { screen } from "../lib/screen.svelte";
  import Gauge from "../components/media/Gauge.svelte";
  import Thumb from "../components/media/Thumb.svelte";
  import CompareTable from "../components/scene/CompareTable.svelte";
  import TagsTable from "../components/scene/TagsTable.svelte";
  import Facts, { type Fact } from "../components/scene/Facts.svelte";
  import Fan from "../components/scene/Fan.svelte";
  import TrackLanguages from "../components/scene/TrackLanguages.svelte";
  import { clueText, type FlacSummary } from "../lib/flac";
  import { ApiError } from "../lib/api";
  import { posterColor } from "../lib/color";
  import {
    changeText,
    copiesLine,
    copiesStatus,
    filesToSort,
    isTrack,
    qualityParts,
    rowVerdict,
    trackFormat,
  } from "../lib/copies";
  import type { Verdict } from "../lib/copies";
  import { sizeText } from "../lib/disks";
  import { errorText, searchErrorText, serviceName } from "../lib/errors";
  import { i18n, t, tn } from "../lib/i18n.svelte";
  import { languageNames } from "../lib/format";
  import { setLight } from "../lib/light.svelte";
  import type { Page } from "../lib/pages";
  import { decoded, follow, hold, href } from "../lib/router.svelte";
  import {
    bigPosterUrl,
    changeRow,
    episodeCode,
    episodeTitle,
    seasonsOf,
    trackOf,
    formatOf,
    groupSeries,
    isComic,
    platformOf,
    loadRows,
    loadSheet,
    loadTags,
    matchOf,
    posterUrl,
    searchRow,
    statusOf,
    existingFolder,
    titleOf,
    volumeCode,
    type Candidate,
    type FolderMatch,
    type ListItem,
    type Row,
    type TrackChoice,
  } from "../lib/rows";
  import { sheetStateText, sheetTable, tracksTable, type Sheet, type Tags } from "../lib/tags";
  import { undo } from "../lib/history";
  import { renames, startRename } from "../lib/renames.svelte";
  import { analysis, refreshSummary, startScan, type RowStatus } from "../lib/scan.svelte";
  import { loadSettings, settings } from "../lib/settings.svelte";
  import { loadWatch, watch } from "../lib/watch.svelte";
  import { SITE_URL } from "../lib/site";

  let { page }: { page: Page } = $props();

  let rows = $state<Row[] | null>(null);
  let filter = $state<RowStatus | "all">("all");
  let error = $state("");
  // The row open on the scene, and what the scene shows.
  let openId = $state<number | null>(null);
  // The key of the open series of books (groupSeries): its volumes show
  // under its row; its scene shows while no volume is open.
  let openSeries = $state<string | null>(null);
  // Under 1000px, whether the scene is over the list.
  let sceneOpen = $state(false);
  let view = $state<"scene" | "pick" | "tracks">("scene");
  // The selection: its mode, the rows chosen, the row of a Shift range.
  let picking = $state(false);
  let chosen = $state<number[]>([]);
  let anchor = $state<number | null>(null);
  // The pick panel: the text searched, a search running, its message.
  let query = $state("");
  let searching = $state(false);
  let searchMessage = $state("");
  // The result of a rename closed by the user, and its undo.
  let dismissed = $state<number | null>(null);
  let askUndo = $state(false);
  let undone = $state<number | null>(null);

  const mediaType = $derived(page.mediaType!);

  onMount(() => {
    if (!settings.data) loadSettings().catch(() => {});
    loadWatch().catch(() => {});
    const leave = (event: KeyboardEvent) => {
      if (event.key === "Escape" && picking) endPicking();
    };
    window.addEventListener("keydown", leave);
    return () => {
      window.removeEventListener("keydown", leave);
      setLight(null);
    };
  });

  // Read again at each analysis, and when the media type changes.
  $effect(() => {
    void analysis.changes;
    const wanted = mediaType;
    const release = hold();
    loadRows(wanted)
      .then((found) => {
        if (wanted !== mediaType) return release();
        rows = found;
        untrack(() => {
          if (openId === null || !found.some((row) => row.id === openId)) {
            // The first Ready row; else the first one, on its results.
            const first = found.find((row) => statusOf(row) === "ok") ?? found[0];
            openId = first?.id ?? null;
            view = first && first.status !== "ok" ? "pick" : "scene";
            query = first ? (first.query ?? titleOf(first)) : "";
          }
        });
        const lit = found.find((row) => row.id === openId);
        decoded([
          ...found.slice(0, 16).map((row) => posterUrl(matchOf(row)?.poster ?? null)),
          bigPosterUrl(lit ? (matchOf(lit)?.poster ?? null) : null),
        ]).then(release);
      })
      .catch((exc) => {
        error = errorText(exc);
        release();
      });
  });

  $effect(() => {
    void mediaType;
    untrack(() => {
      // No rows of the type before: they would be drawn in this one's layout.
      rows = null;
      filter = "all";
      endPicking();
      openId = null;
      openSeries = null;
    });
  });

  const shown = $derived(
    rows === null ? [] : filter === "all" ? rows : rows.filter((row) => statusOf(row) === filter),
  );
  const ready = $derived(rows?.filter((row) => statusOf(row) === "ok") ?? []);
  const open = $derived(rows?.find((row) => row.id === openId) ?? null);
  const books = $derived(mediaType === "books");
  // The books: the volumes of a series share a row (as the desktop app).
  const items = $derived<ListItem[]>(
    books ? groupSeries(shown) : shown.map((row) => ({ kind: "row", row })),
  );
  const seriesOpen = $derived(
    items.find(
      (item): item is Extract<ListItem, { kind: "series" }> =>
        item.kind === "series" && item.key === openSeries,
    ) ?? null,
  );
  const selection = $derived(ready.filter((row) => chosen.includes(row.id)));
  const destinations = $derived(settings.data?.folders[mediaType] ?? []);
  const mode = $derived(settings.data?.settings.file_mode as string | undefined);
  const rename = $derived(
    renames.current?.media_type === mediaType && renames.current.id !== dismissed
      ? renames.current
      : null,
  );
  const renaming = $derived(rename?.status === "running");
  const scan = $derived(analysis.summary?.scan ?? null);

  // A series counts its episodes; the other rows count one.
  const episodic = $derived(mediaType === "tv");
  // Music: a grid of covers, an album or a track per tile, counted in tracks.
  const music = $derived(mediaType === "music");

  // The tags a rename writes into the tracks of the album open: asked again
  // when the album, its match or the settings change.
  let tags = $state<{ key: string; tags: Tags } | null>(null);
  const tagsKey = $derived(
    music && open && open.selected !== null
      ? [
          open.id,
          open.selected,
          open.files.length,
          mode,
          settings.data?.settings.music_write_tags,
          settings.data?.settings.music_replace_tags,
        ].join(":")
      : "",
  );
  $effect(() => {
    const key = tagsKey;
    const id = open?.id;
    if (!key || id === undefined || !settings.data?.settings.music_write_tags || mode === "link") {
      return;
    }
    loadTags(id)
      .then((found) => {
        if (key === tagsKey) tags = found ? { key, tags: found } : null;
      })
      .catch(() => {});
  });
  const openTags = $derived(tags && tags.key === tagsKey ? tags.tags : null);

  // The sheet a rename writes into the book or comic open: asked again when
  // the row, its match or the settings change.
  let sheet = $state<{ key: string; sheet: Sheet } | null>(null);
  const sheetKey = $derived(
    books && open && open.selected !== null
      ? [
          open.id,
          open.selected,
          mode,
          settings.data?.settings.book_write_series,
          settings.data?.settings.book_replace_series,
        ].join(":")
      : "",
  );
  $effect(() => {
    const key = sheetKey;
    const id = open?.id;
    if (!key || id === undefined || !settings.data?.settings.book_write_series || mode === "link") {
      return;
    }
    loadSheet(id)
      .then((found) => {
        if (key === sheetKey) sheet = found ? { key, sheet: found } : null;
      })
      .catch(() => {});
  });
  const openSheet = $derived(sheet && sheet.key === sheetKey ? sheet.sheet : null);
  const games = $derived(mediaType === "games");
  // The consoles the games are recognized on, for the empty screen.
  const CONSOLES = [
    "NES",
    "SNES",
    "N64",
    "GameCube",
    "Wii",
    "Game Boy",
    "GBA",
    "DS",
    "Switch",
    "PlayStation",
    "PS2",
    "PSP",
    "Mega Drive",
    "Dreamcast",
  ];

  async function analyze() {
    error = "";
    try {
      await startScan();
    } catch (exc) {
      error = errorText(exc);
    }
  }

  function units(list: Row[]): number {
    return episodic || music ? list.reduce((sum, row) => sum + row.files.length, 0) : list.length;
  }

  /** The key of "Which … is it?": per kind for music (album or track). */
  const whichKey = $derived(open && music ? `web_which_${open.kind}` : `web_which_${mediaType}`);

  // The tracks of an album shown on the scene, before "+ N tracks".
  const TRACKS_SHOWN = 6;

  function count(status: RowStatus): number {
    return units(rows?.filter((row) => statusOf(row) === status) ?? []);
  }

  // The episodes of the open series: all of them, or the first ones.
  let allEpisodes = $state(false);
  // "Change folder": the question of the folders of the open series again.
  let askFolder = $state(false);
  // The episodes of the open series folded away (a click on its row again).
  let folded = $state(false);
  const EPISODES_SHOWN = 4;

  // ------------------------------------------------------------- Light

  const lit = $derived.by(() => {
    if (selection.length) return matchOf(selection[0])?.poster ?? null;
    if (!open && seriesOpen) return matchOf(seriesOpen.rows[0])?.poster ?? null;
    return open ? (matchOf(open)?.poster ?? null) : null;
  });

  $effect(() => {
    const url = bigPosterUrl(lit);
    // The tracks of a row are a working list: the halo goes out.
    if (!url || (view === "tracks" && !selection.length)) {
      setLight(null);
      return;
    }
    posterColor(url).then((color) => setLight(color ?? "251, 96, 72"));
  });

  // --------------------------------------------------------- Selection

  function endPicking() {
    picking = false;
    chosen = [];
    anchor = null;
  }

  function toggle(row: Row) {
    if (statusOf(row) !== "ok") return;
    chosen = chosen.includes(row.id) ? chosen.filter((id) => id !== row.id) : [...chosen, row.id];
    anchor = row.id;
    if (!chosen.length) endPicking();
  }

  /** The Ready rows shown between the anchor and a row, both included. */
  function range(row: Row) {
    const ids = shown.map((one) => one.id);
    const from = ids.indexOf(anchor ?? openId ?? row.id);
    const to = ids.indexOf(row.id);
    const [a, b] = from < to ? [from, to] : [to, from];
    const inRange = shown
      .slice(Math.max(0, a), b + 1)
      .filter((one) => statusOf(one) === "ok")
      .map((one) => one.id);
    chosen = [...new Set([...chosen, ...inRange])];
  }

  function mark(row: Row) {
    if (!picking) {
      picking = true;
      chosen = [];
    }
    toggle(row);
  }

  function click(row: Row, event: MouseEvent) {
    if (picking) {
      if (event.shiftKey) range(row);
      else toggle(row);
      return;
    }
    if (event.metaKey || event.ctrlKey) {
      picking = true;
      chosen = [open, row]
        .filter((one): one is Row => !!one && statusOf(one) === "ok")
        .map((one) => one.id)
        .filter((id, i, all) => all.indexOf(id) === i);
      anchor = row.id;
      if (!chosen.length) endPicking();
      return;
    }
    if (event.shiftKey && statusOf(row) === "ok") {
      picking = true;
      range(row);
      return;
    }
    openRow(row);
  }

  function openRow(row: Row) {
    if (row.id !== openId) {
      allEpisodes = false;
      folded = false;
      askFolder = false;
    } else if (episodic && !screen.narrow) {
      // The open series again: fold or unfold its episodes. Narrow, a click
      // opens the scene over the list, so the fold is the word under them.
      folded = !folded;
    }
    openId = row.id;
    anchor = row.id;
    // A volume keeps its series open; any other row closes it.
    const key = row.series?.key ?? null;
    openSeries = items.some((item) => item.kind === "series" && item.key === key) ? key : null;
    searchMessage = "";
    query = row.query ?? titleOf(row);
    // A PDF of images asks "comic or book?" on its scene.
    view = row.status === "ok" || row.kind_pending ? "scene" : "pick";
    sceneOpen = true;
  }

  /** A series of books: its scene, and its volumes under its row; a click
   * on the open one again folds or unfolds them. */
  function openSeriesRow(key: string) {
    if (picking) return;
    if (key === openSeries && openId === null && !screen.narrow) {
      folded = !folded;
    } else {
      folded = false;
    }
    openSeries = key;
    openId = null;
    anchor = null;
    view = "scene";
    sceneOpen = true;
  }

  /** The least sure volume of a series: its status is the series's. */
  function leastSure(volumes: Row[]): Row {
    const rank = (row: Row) =>
      row.folder_pending || row.language_pending || row.kind_pending
        ? 1
        : (({ ok: readyNotches(row), ambiguous: 2, missing: 0 } as Record<string, number>)[
            row.status
          ] ?? -1);
    return volumes.reduce((least, row) => (rank(row) < rank(least) ? row : least));
  }

  /** "Series · 3 volumes · 1 volume to pick"; "Manga · 3 volumes" or
   * "Comics · 3 volumes" when every volume is sure of it. */
  function seriesNote(volumes: Row[]): string {
    const waiting = volumes.filter((row) => statusOf(row) !== "ok").length;
    const kinds = new Set(volumes.map((row) => matchOf(row)?.comic_kind ?? null));
    const kind = kinds.size === 1 ? [...kinds][0] : null;
    const n = volumes.length;
    return [
      kind === "manga"
        ? tn("batch_manga_volumes", n, "Manga · {n} volume", "Manga · {n} volumes")
        : kind === "comics"
          ? tn("batch_comics_volumes", n, "Comics · {n} volume", "Comics · {n} volumes")
          : tn("batch_series_volumes", n, "Series · {n} volume", "Series · {n} volumes"),
      waiting
        ? tn("batch_volumes_to_pick", waiting, "{n} volume to pick", "{n} volumes to pick")
        : "",
    ]
      .filter(Boolean)
      .join(" · ");
  }

  /** The title of a volume; "" when it has none of its own (a comic named
   * by its series and number). */
  function volumeTitle(row: Row): string {
    const match = matchOf(row);
    if (!match) return "";
    if (match.service) return row.series?.volume_title ?? "";
    return match.from_file && match.title === row.series?.name ? "" : (match.title ?? "");
  }

  /** The service a match was found with: its own (a comic service), else
   * the one of the media type. */
  function foundWith(match: Candidate): string {
    if (match.from_file) return t("batch_found_none", "no database");
    return match.service ? serviceName(match.service) : service();
  }

  /** "Manga" or "Comics" when it is sure, else "". */
  function comicKindText(match: Candidate | null | undefined): string {
    if (match?.comic_kind === "manga") return t("batch_kind_manga", "Manga");
    if (match?.comic_kind === "comics") return t("batch_kind_comics", "Comics");
    return "";
  }

  function seriesBy(volumes: Row[]): string {
    return volumes.map((row) => matchOf(row)?.by).find(Boolean) ?? "";
  }

  /** What the scene of a series says: where it was read, the services, the
   * format, its files and their size. */
  function seriesFacts(volumes: Row[]): Fact[] {
    const read = [...new Set(volumes.map((row) => seriesSourceText(row.series?.source ?? "")))];
    const files = volumes.flatMap((row) => row.files);
    const formats = [...new Set(files.map(formatOf).filter(Boolean))].sort();
    const total = volumes.reduce((sum, row) => sum + (row.size ?? 0), 0);
    const list: Fact[] = [
      { label: t("batch_series_read_in", "Series read in"), value: read.join(", ") },
    ];
    const via = [
      ...new Set(
        volumes
          .filter((row) => statusOf(row) === "ok")
          .map((row) => {
            const match = matchOf(row);
            return match ? foundWith(match) : "";
          })
          .filter(Boolean),
      ),
    ];
    if (via.length) {
      list.push({ label: t("web_fact_found_via", "Recognized via"), value: via.join(", ") });
    }
    list.push({
      label: t("web_fact_format", "Format"),
      value: [
        formats.join(", "),
        tn("web_n_files", files.length, "{n} file", "{n} files"),
        size(total),
      ]
        .filter(Boolean)
        .join(" · "),
    });
    return list;
  }

  /** "That's not it": the results and the search, for the open row. */
  function openPicker(row: Row) {
    searchMessage = "";
    query = row.query ?? titleOf(row);
    view = "pick";
  }

  // ------------------------------------------------------ Changes

  function replace(changed: Row) {
    if (rows) rows = rows.map((row) => (row.id === changed.id ? changed : row));
    refreshSummary().catch(() => {});
  }

  async function pick(index: number) {
    if (!open) return;
    error = "";
    try {
      replace(await changeRow(open.id, { selected: index }));
      view = "scene";
    } catch (exc) {
      error = errorText(exc);
    }
  }

  /** Say what the PDF of the open row is: it is searched again as that. */
  async function setPdfKind(kind: "comic" | "book") {
    if (!open) return;
    error = "";
    try {
      replace(await changeRow(open.id, { pdf_kind: kind }));
    } catch (exc) {
      error = exc instanceof ApiError && exc.status === 409 ? searchErrorText(exc) : errorText(exc);
    }
  }

  async function chooseLanguage(track: TrackChoice, language: string | null) {
    if (!open) return;
    error = "";
    try {
      replace(
        await changeRow(open.id, {
          track_language: { kind: track.kind, position: track.position, language },
        }),
      );
    } catch (exc) {
      error = errorText(exc);
    }
  }

  /** Let the open row go without the languages it waits for, or not. */
  async function forceLanguages(forced: boolean) {
    if (!open) return;
    error = "";
    try {
      replace(await changeRow(open.id, { languages_forced: forced }));
    } catch (exc) {
      error = errorText(exc);
    }
  }

  async function search(event: SubmitEvent) {
    event.preventDefault();
    if (!open || !query.trim()) return;
    searching = true;
    searchMessage = "";
    try {
      const found = await searchRow(open.id, query.trim());
      replace(found);
      if (!found.candidates.length) {
        searchMessage = t("web_pick_nothing", "Nothing found for “{query}”.", {
          query: query.trim(),
        });
      }
    } catch (exc) {
      searchMessage =
        exc instanceof ApiError && exc.status === 409 ? searchErrorText(exc) : errorText(exc);
    } finally {
      searching = false;
    }
  }

  /** The folder of a series that has some already, or "new". */
  async function chooseFolder(folder: number | "new") {
    if (!open) return;
    error = "";
    try {
      replace(await changeRow(open.id, { folder }));
      askFolder = false;
    } catch (exc) {
      error = errorText(exc);
    }
  }

  async function choose(index: number) {
    if (!open) return;
    try {
      replace(await changeRow(open.id, { destination: index }));
    } catch (exc) {
      error = errorText(exc);
    }
  }

  async function undoRename() {
    const operation = rename?.result?.operation;
    if (!operation || !rename) return;
    error = "";
    try {
      await undo(operation);
      undone = rename.id;
      askUndo = false;
      await refreshSummary();
    } catch (exc) {
      error = errorText(exc);
    }
  }

  async function renameNow() {
    error = "";
    dismissed = null;
    try {
      await startRename(mediaType, selection.length ? selection.map((row) => row.id) : undefined);
      endPicking();
      sceneOpen = true;
    } catch (exc) {
      error = errorText(exc);
    }
  }

  // --------------------------------------------------------- Texts

  function time(value: string): string {
    return new Intl.DateTimeFormat(i18n.language, { timeStyle: "short" }).format(new Date(value));
  }

  function size(bytes: number | undefined): string {
    return bytes ? sizeText(bytes, i18n.language) : "";
  }

  function modeWord(): string {
    switch (mode) {
      case "link":
        return t("web_mode_link_word", "hard link");
      case "copy":
        return t("web_mode_copy_word", "copy");
      default:
        return t("web_mode_move_word", "moved");
    }
  }

  /** The service that found the matches of this media type. */
  function service(): string {
    const category = { movies: "video", tv: "video" }[mediaType] ?? mediaType;
    const id = settings.data?.settings[`preferred_api_${category}`] as string | undefined;
    return settings.data?.services[category]?.find((one) => one.id === id)?.name ?? "";
  }

  /** "Season 1 · 7 episodes", "Seasons 1–2 · 12 episodes". */
  function seasonLine(row: Row): string {
    const seasons = seasonsOf(row);
    const episodes = tn("web_n_episodes", row.files.length, "{n} episode", "{n} episodes");
    if (!seasons.length) return episodes;
    const season =
      seasons.length === 1
        ? t("web_season_n", "Season {n}", { n: seasons[0] })
        : t("web_seasons_range", "Seasons {from}–{to}", {
            from: seasons[0],
            to: seasons[seasons.length - 1],
          });
    return `${season} · ${episodes}`;
  }

  /** The folder a row goes to: its destination, and the folders of its new
   * name ("…/Breaking Bad/Season 1/"). */
  function targetOf(row: Row): string {
    const name = row.files[0]?.new_name;
    if (!name) return "";
    const folder = folderOf(row);
    if (!episodic && !(music && row.kind === "album")) return `${folder}/${name}`;
    const parts = name.split("/").slice(0, -1);
    return `${folder}/${parts.join("/")}/`;
  }

  /** "Season 2", "Seasons 1 and 3", "Seasons 1 to 4". */
  function seasonsText(seasons: number[]): string {
    if (seasons.length === 1) return t("web_season_n", "Season {n}", { n: seasons[0] });
    const [from, to] = [seasons[0], seasons[seasons.length - 1]];
    if (seasons.length > 2 && to - from === seasons.length - 1) {
      return t("web_seasons_range", "Seasons {from}–{to}", { from, to });
    }
    const list = new Intl.ListFormat(i18n.language, { type: "conjunction" }).format(
      seasons.map(String),
    );
    return t("web_seasons_list", "Seasons {list}", { list });
  }

  /** What a folder already holds: "Seasons 1 and 2 · 28 episodes". */
  function contentOf(match: FolderMatch): string {
    return [
      match.seasons.length ? seasonsText(match.seasons) : "",
      match.episodes ? tn("web_n_episodes", match.episodes, "{n} episode", "{n} episodes") : "",
    ]
      .filter(Boolean)
      .join(" · ");
  }

  /** The line under the path: how the folder was found, what it holds. */
  function foundText(match: FolderMatch, row: Row): string {
    const services: Record<string, string> = { tmdb: "TMDB", tvdb: "TVDB", imdb: "IMDb" };
    let how: string;
    if ((row.series_folder?.matches.length ?? 0) > 1) {
      how = t("web_existing_chosen", "Existing folder, chosen by you.");
    } else if (match.how === "id" && match.source === "nfo") {
      how = t("web_existing_by_nfo", "Existing folder, recognized by its tvshow.nfo file.");
    } else if (match.how === "id") {
      how = t("web_existing_by_id", "Existing folder, recognized by its {service} id.", {
        service: services[match.source ?? ""] ?? match.source ?? "",
      });
    } else if (match.how === "history") {
      how = t("web_existing_by_history", "Existing folder, where S.O.K put this series before.");
    } else if (match.title && match.title !== titleOf(row)) {
      how = t("web_existing_by_title", "Existing folder, recognized by another title, {title}.", {
        title: match.title,
      });
    } else {
      how = t("web_existing_by_name", "Existing folder, recognized by its name.");
    }
    let content = "";
    if (match.seasons.length === 1) {
      content = t("web_season_already", "{season} already put away.", {
        season: seasonsText(match.seasons),
      });
    } else if (match.seasons.length) {
      content = t("web_seasons_already", "{seasons} already put away.", {
        seasons: seasonsText(match.seasons),
      });
    } else if (match.episodes) {
      content = t("web_episodes_already", "{episodes} already there.", {
        episodes: tn("web_n_episodes", match.episodes, "{n} episode", "{n} episodes"),
      });
    }
    return [how, content].filter(Boolean).join(" ");
  }

  /** A path that breaks after its slashes, never inside a name. */
  function breakable(path: string): string[] {
    return path.split(/(?<=\/)/);
  }

  function folderOf(row: Row): string {
    if (comicsFolder(row)) return comicsFolder(row);
    return destinations[row.destination < destinations.length ? row.destination : 0] ?? "";
  }

  /** The comics folder, for a comic of the Books tab when one is set. */
  function comicsFolder(row: Row): string {
    if (!books || !isComic(row.files[0])) return "";
    return settings.data?.folders.comics?.[0] ?? "";
  }

  // ------------------------------------------- A copy the library has

  /** The second line of a row the library has, before "was …": [text,
   * part in ink]; null when the library has none of its files. */
  function copiesText(row: Row): [string, string] | null {
    const line = copiesLine(row);
    if (!line) return null;
    const there = `${t("copies_row_there", "Already in your library")} · `;
    switch (line.kind) {
      case "better":
        return [`${t("copies_row_better", "Better version")} · `, line.change];
      case "unknown":
        return [there + t("copies_row_unknown", "quality unknown"), ""];
      case "same":
        return [there + t("copies_row_same", "same quality"), ""];
      case "in":
        return [there, t("copies_row_in", "in {quality}", { quality: line.quality })];
      case "there_better":
        return [there, t("copies_row_better_there", "better")];
      case "pack":
        return [packText(row), ""];
    }
  }

  /** "3 better · 2 new · 1 already there" of a season pack. */
  function packText(row: Row): string {
    const pack = row.copies?.pack ?? {};
    const parts: string[] = [];
    if (pack.better) parts.push(tn("copies_pack_better", pack.better, "{n} better", "{n} better"));
    if (pack.new) parts.push(tn("copies_pack_new", pack.new, "{n} new", "{n} new"));
    if (pack.not_better) {
      parts.push(
        tn("copies_pack_there", pack.not_better, "{n} already there", "{n} already there"),
      );
    }
    if (pack.unsure) parts.push(tn("copies_pack_unsure", pack.unsure, "{n} unsure", "{n} unsure"));
    return parts.join(" · ");
  }

  /** The line of a music tile the library has, short enough for its
   * width: "MP3 → FLAC · to replace", "already there, FLAC". */
  function tileVerdict(row: Row): string {
    const found = (row.copies?.files ?? []).filter((v): v is Verdict => v !== null);
    if (!found.length) return "";
    const better = found.filter((v) => v.verdict === "better");
    if (better.length === found.length) {
      const word = copiesWord(row);
      return word ? `${changeText(better[0])} · ${word}` : changeText(better[0]);
    }
    if (new Set(found.map((v) => v.verdict)).size === 1) return episodeVerdict(found[0])[0];
    return packText(row);
  }

  // ------------------------------------------------------ Suspect FLAC

  /** Whether the FLAC of a row wait to be read before they replace
   * anything (a verdict "checking"). */
  function flacChecking(row: Row): boolean {
    return (row.copies?.files ?? []).some((v) => v?.reason === "checking");
  }

  /** The line of a music tile with suspect FLAC, or whose FLAC are read:
   * [text, tone]; null for none. */
  function flacTile(row: Row): [string, "caution" | "faint"] | null {
    if (row.status !== "ok") return null;
    if (flacChecking(row)) return [t("flac_tile_checking", "Reading the sound…"), "faint"];
    if (!row.flac?.suspect.length) return null;
    return row.copies_pending
      ? [t("flac_tile_pick", "Suspect FLAC · to pick"), "caution"]
      : [t("flac_tile_ready", "Suspect FLAC · ready"), "caution"];
  }

  /** Why a suspect FLAC waits, or is sorted as it is; "" for none. */
  function flacNote(row: Row): string {
    if (row.status !== "ok") return "";
    if (flacChecking(row)) {
      return t(
        "flac_note_checking",
        "S.O.K reads the sound of these FLAC before it compares them: a few seconds.",
      );
    }
    if (!row.flac?.suspect.length) return "";
    if ((row.copies?.files ?? []).some((v) => v?.reason === "suspect")) {
      return t(
        "flac_note_pick",
        "This FLAC was likely made from a compressed file (MP3, AAC…): it does not count as a better version. <b>Your call.</b>",
      );
    }
    return t(
      "flac_note_ready",
      "This FLAC was likely made from a compressed file (MP3, AAC…). Your library does not have this album: <b>it is sorted like the others</b>, and the library check will point it out.",
    );
  }

  /** The number and the title of a track from its file name. */
  function suspectLine(path: string): [string, string] {
    const bare = (path.split(/[\\/]/).pop() ?? path).replace(/\.[^.]+$/, "");
    const found = /^\s*(?:\d+-)?(\d{1,3})\b\s*[-._]?\s*/.exec(bare);
    if (!found) return ["", bare];
    return [found[1].padStart(2, "0"), bare.slice(found[0].length) || bare];
  }

  /** The word at the right of a row the library has, while it waits. */
  function copiesWord(row: Row): string {
    switch (copiesStatus(row)) {
      case "replace":
        return t("copies_status_replace", "to replace");
      case "pick":
        return t("copies_status_pick", "to pick");
      case "left":
        return t("copies_status_left", "left");
      default:
        return "";
    }
  }

  /** What an episode of a pack is: [text, tone]. */
  function episodeVerdict(verdict: Verdict | null): [string, "ink" | "accent" | "faint"] {
    if (!verdict) return [t("copies_episode_new", "new"), "ink"];
    if (verdict.verdict === "better") return [changeText(verdict), "accent"];
    if (verdict.verdict === "unsure") return [t("copies_episode_unsure", "unsure"), "accent"];
    const old = isTrack(verdict) ? trackFormat(verdict.old) : qualityParts(verdict.old).resolution;
    const there = t("copies_episode_there", "already there");
    return [old ? `${there}, ${old}` : there, "faint"];
  }

  function readFromText(where: string): string {
    const names: Record<string, string> = {
      name: t("copies_from_name", "file name"),
      history: t("copies_from_history", "original name"),
      file: t("copies_from_file", "the file"),
    };
    return names[where] ?? where;
  }

  /** The destination of the scene of a movie the library has: where the
   * old copy goes once replaced, else where it is, and why the file stays. */
  const copiesPlace = $derived.by(() => {
    const copies = open?.copies;
    const verdict = copies?.files[0];
    if (!open || !copies || !verdict || open.files.length !== 1) return null;
    const goes = copies.replace || copies.state === "better";
    if (goes) {
      const days = Number(settings.data?.settings.library_trash_days ?? 30);
      return {
        label: tn(
          "copies_old_to_trash",
          days,
          "The old one goes to the trash, {n} day",
          "The old one goes to the trash, {n} days",
        ),
        path: verdict.trash,
        note: "",
      };
    }
    const note =
      copies.state === "unsure"
        ? t(
            "copies_note_unsure",
            "S.O.K cannot read the quality of the old file. <b>Your call.</b>",
          )
        : verdict.reason === "same"
          ? t(
              "copies_note_same",
              "Your library already has it, <b>in the same quality</b>. This file stays where it is.",
            )
          : t(
              "copies_note_better",
              "Your library already has it, <b>better</b>. This file stays where it is.",
            );
    return { label: t("copies_already_here", "Already here"), path: verdict.old_path, note };
  });

  /** The sheet of a movie the library has: the subtitles of the old copy
   * kept for the new one, once it goes. */
  const copiesFacts = $derived.by<Fact[]>(() => {
    const verdict = open?.copies?.files[0];
    if (!open?.copies || !verdict || !(open.copies.replace || open.copies.state === "better")) {
      return [];
    }
    return verdict.kept_subtitles.length
      ? [
          {
            label: t("copies_subtitles_kept", "Subtitles kept"),
            value: verdict.kept_subtitles.join(", "),
          },
        ]
      : [];
  });

  /** The sheet of a season pack the library has: where the old qualities
   * were read, what Replace sends to the trash, what stays. */
  const packFacts = $derived.by<Fact[]>(() => {
    const copies = open?.copies;
    if (!open || !copies || open.files.length < 2) return [];
    const ask = copies.replace || copies.state === "better" || copies.state === "unsure";
    const sorted = new Set(filesToSort(open, ask).map((file) => file.path));
    const list: Fact[] = [];
    const leaving = copies.files.filter((v): v is Verdict => v !== null);
    const read = [...new Set(leaving.filter((v) => v.old.resolution).map((v) => v.old.read_from))];
    if (read.length) {
      list.push({
        label: t("copies_old_read_in", "Old quality read in"),
        value: read.map(readFromText).sort().join(", "),
      });
    }
    const trashed = open.files
      .map((file, i) => [file, copies.files[i]] as const)
      .filter(([file, v]) => v && sorted.has(file.path))
      .map(([, v]) => v as Verdict);
    if (trashed.length) {
      const count = music
        ? tn("web_n_tracks", trashed.length, "{n} track", "{n} tracks")
        : tn("copies_episodes", trashed.length, "{n} episode", "{n} episodes");
      const bytes = trashed.reduce((sum, v) => sum + (v.old_size ?? 0), 0);
      list.push({
        label: t("copies_to_trash", "Goes to the trash"),
        value: bytes ? `${count} · ${size(bytes)}` : count,
      });
    }
    const stays = open.files.filter((file) => !sorted.has(file.path));
    if (stays.length) {
      list.push({
        label: t("copies_stays", "Stays in the downloads"),
        value: stays
          .map((file) =>
            music
              ? (trackOf(file).number ?? file.name)
              : (episodeCode(file)?.slice(3) ?? file.name),
          )
          .join(", "),
      });
    }
    return list;
  });

  /** Replace the copies of the library with the open row, or no longer. */
  async function setReplace(value: boolean) {
    if (!open) return;
    error = "";
    try {
      replace(await changeRow(open.id, { replace: value }));
    } catch (exc) {
      error = errorText(exc);
    }
  }

  function was(row: Row): string {
    const first = row.files[0]?.name ?? "";
    return row.files.length > 1
      ? tn("web_was_more", row.files.length - 1, "was {name} +{n}", "was {name} +{n}", {
          name: first,
        })
      : t("web_was", "was {name}", { name: first });
  }

  const sources = $derived(settings.data?.folders.sources ?? []);
  const sourcesText = $derived(
    new Intl.ListFormat(i18n.language, { type: "conjunction" }).format(sources),
  );

  const facts = $derived.by<Fact[]>(() => {
    if (!open) return [];
    const list: Fact[] = [];
    const match = matchOf(open);
    if (books) {
      if (match?.publisher) {
        list.push({ label: t("web_fact_publisher", "Publisher"), value: match.publisher });
      }
      const format = formatOf(open.files[0]);
      list.push({
        label: t("web_fact_format", "Format"),
        value: [format, size(open.size)].filter(Boolean).join(" · "),
      });
      if (open.pdf?.images_only) {
        list.push({
          label: t("batch_content", "Content"),
          value: t("batch_images_only", "images only"),
        });
      }
      if (match?.isbn) list.push({ label: "ISBN", value: match.isbn });
      if (comicKindText(match)) {
        list.push({ label: t("batch_comic_type", "Type"), value: comicKindText(match) });
      }
      if (match?.from_file) {
        list.push({
          label: t("batch_series_read_in", "Series read in"),
          value: seriesSourceText(match.series_source ?? ""),
        });
      }
    } else {
      if (open.quality) list.push({ label: t("web_fact_quality", "Quality"), value: open.quality });
      if (open.size) list.push({ label: t("web_fact_size", "Size"), value: size(open.size) });
      if (open.files.length > 1) {
        list.push({ label: t("web_fact_files", "Files"), value: String(open.files.length) });
      }
      list.push(...trackFacts(open));
      list.push({ label: t("web_mode", "Mode"), value: modeWord() });
    }
    if (match && foundWith(match)) {
      list.push({ label: t("web_fact_found_via", "Recognized via"), value: foundWith(match) });
    }
    return list;
  });

  /** A sentence cut around its <b></b> part: [before, bold, after]. */
  function boldParts(text: string): [string, string, string] {
    const found = text.match(/^(.*?)<b>(.*?)<\/b>(.*)$/s);
    return found ? [found[1], found[2], found[3]] : [text, "", ""];
  }

  /** Where the series of a comic was read. */
  function seriesSourceText(source: string): string {
    const texts: Record<string, [string, string]> = {
      name: ["batch_series_from_name", "file name"],
      comicinfo: ["batch_series_from_comicinfo", "ComicInfo.xml"],
      epub: ["batch_series_from_epub", "EPUB sheet"],
      folder: ["batch_series_from_folder", "series folder"],
    };
    const [key, fallback] = texts[source] ?? texts.name;
    return t(key, fallback);
  }

  /** The line under the title of a comic read from its file: "Astérix ·
   * Volume 38", or "Volume 103" when its title is the series; of a series a
   * comic service found: "1997 · Eiichirō Oda · Volume 2". */
  function comicLine(row: Row): string {
    const match = matchOf(row);
    if (!match || match.series_number == null) return "";
    const volume = t("batch_volume_n", "Volume {n}", { n: match.series_number });
    if (match.service) {
      // A series a comic service found: its year and authors, then the volume.
      return [match.year, match.by, volume].filter(Boolean).join(" · ");
    }
    if (!match.from_file) return "";
    return match.series && match.series !== match.title ? `${match.series} · ${volume}` : volume;
  }

  /** The tracks of the videos of a row without a language, and those a
   * rename fills in. */
  function trackFacts(row: Row): Fact[] {
    const read = row.files.map((file) => file.tracks).filter((tracks) => tracks != null);
    // The tracks of the row (the 2nd audio track of every episode is one),
    // when the server gives them; else those of each file.
    const listed = row.track_languages?.tracks;
    const audio = listed
      ? listed.filter((track) => track.kind === "audio").length
      : read.reduce((sum, tracks) => sum + tracks.audio, 0);
    const subtitles = listed
      ? listed.filter((track) => track.kind === "subtitles").length
      : read.reduce((sum, tracks) => sum + tracks.subtitles, 0);
    const filled = read.flatMap((tracks) => tracks.filled);
    // They open the tracks, to give them a language.
    const onclick = row.track_languages ? () => (view = "tracks") : undefined;
    const list: Fact[] = [];
    const count = (n: number) => tn("web_tracks", n, "{n} track", "{n} tracks");
    if (audio) {
      list.push({
        label: t("web_fact_audio_no_language", "Audio without a language"),
        value: count(audio),
        tone: "caution",
        onclick,
      });
    }
    if (subtitles) {
      list.push({
        label: t("web_fact_subtitles_no_language", "Subtitles without a language"),
        value: count(subtitles),
        tone: "caution",
        onclick,
      });
    }
    if (filled.length) {
      list.push({
        label: t("web_fact_languages_filled", "Filled in when renaming"),
        value: languageNames(filled, i18n.language),
      });
    }
    return list;
  }

  const selectionFacts = $derived.by<Fact[]>(() => {
    const total = selection.reduce((sum, row) => sum + (row.size ?? 0), 0);
    return [
      ...(total ? [{ label: t("web_fact_size", "Size"), value: size(total) }] : []),
      { label: t("web_mode", "Mode"), value: modeWord() },
      { label: t("web_to", "To"), value: destinations[0] ?? "—" },
    ];
  });

  const left = $derived([
    ...(rename?.result?.skipped ?? []).map((one) => ({ file: one.file, why: one.reason })),
    ...(rename?.result?.errors ?? []).map((one) => ({ file: one.file, why: one.error })),
  ]);

  /** "Hard link to /media/Movies. The files also stay in /downloads…" */
  const modeNote = $derived.by(() => {
    if (!destinations[0])
      return t("web_no_destination", "No destination folder yet: choose one in Settings.");
    const folder = withComics(destinations[0]);
    switch (mode) {
      case "link":
        return t(
          "web_note_link",
          "Hard link to {folder}. The files also stay in {sources} to keep seeding.",
          { folder, sources: sourcesText },
        );
      case "copy":
        return t("web_note_copy", "Copy to {folder}. The originals stay in {sources}.", {
          folder,
          sources: sourcesText,
        });
      default:
        return t("web_note_move", "Moved to {folder}: the files leave {sources}.", {
          folder,
          sources: sourcesText,
        });
    }
  });

  /** The books folder, and the comics folder when comics go elsewhere:
   * "/media/Books, the comics to /media/Comics". */
  function withComics(folder: string): string {
    const comics = books ? (settings.data?.folders.comics?.[0] ?? "") : "";
    if (!comics || comics === folder || !rows?.some((row) => isComic(row.files[0]))) {
      return folder;
    }
    return t("web_folder_with_comics", "{folder}, the comics to {comics}", { folder, comics });
  }

  /** The notches of a Ready row: 5 with the year of the file, 4 from its
   * title only, 3 for a comic read from its file alone (as the desktop app). */
  function readyNotches(row: Row): number {
    if (matchOf(row)?.from_file) return 3;
    return row.year ? 5 : 4;
  }

  const FILTERS = $derived<[RowStatus | "all", string][]>([
    ["all", t("web_all", "All")],
    ["ok", t("web_ready_plural", "Ready")],
    ["ambiguous", t("web_to_pick", "To pick")],
    ["missing", t("web_not_found_plural", "Not found")],
  ]);
</script>

{#snippet suspectList(flac: FlacSummary)}
  {@const hidden = flac.suspect.length - 3}
  {@const clean = flac.tracks - flac.suspect.length}
  <!-- Three suspect tracks are enough to see the clue; the others are counted. -->
  <div class="mt-[18px] grid w-full">
    {#each flac.suspect.slice(0, 3) as track (track.path)}
      {@const [number, title] = suspectLine(track.path)}
      <div
        class="grid grid-cols-[30px_minmax(0,1fr)_auto] gap-2 border-t border-line py-[7px] text-[14px]"
      >
        <span class="font-mono text-[12.5px] text-faint">{number || "·"}</span>
        <span class="truncate">{title}</span>
        <span class="text-[13px] text-caution">{clueText(track)}</span>
      </div>
    {/each}
    {#if hidden > 0 || clean > 0}
      <div class="border-t border-line py-[7px] text-[13px] text-muted">
        {[
          hidden > 0
            ? tn("flac_more_suspect", hidden, "+ {n} suspect track", "+ {n} suspect tracks")
            : "",
          clean > 0
            ? tn(
                "web_library_suspect_rest",
                clean,
                "{n} other track, nothing suspect",
                "{n} other tracks, nothing suspect",
              )
            : "",
        ]
          .filter(Boolean)
          .join(" · ")}
      </div>
    {/if}
  </div>
{/snippet}

{#snippet languageQuestion(row: Row)}
  <!-- It waits for the languages of its tracks: the question first. -->
  <div class="mt-6 w-full">
    <p class="text-[17px] font-semibold tracking-[-0.01em]">
      {t("web_language_pending_title", "Which language?")}
    </p>
    <p class="mt-1 text-[13.5px] text-muted">
      {t(
        "web_language_pending_why",
        "A track has no language S.O.K is sure of: the video waits for your choice before it is put away.",
      )}
    </p>
    <div class="mt-3.5 flex flex-wrap gap-2.5">
      <button type="button" class="key key-sm" onclick={() => (view = "tracks")}>
        {t("web_language_pending_choose", "Choose the languages")}
      </button>
      <button type="button" class="key key-sm" onclick={() => forceLanguages(true)}>
        {t("web_languages_force", "Put away without these languages")}
      </button>
    </div>
  </div>
{/snippet}

{#snippet seriesRow(key: string, name: string, volumes: Row[])}
  {@const first = matchOf(volumes[0])}
  {@const isOpen = key === openSeries && !picking}
  {@const format = [...new Set(volumes.map((row) => formatOf(row.files[0])).filter(Boolean))][0]}
  <div
    role="button"
    aria-current={isOpen && openId === null ? "true" : undefined}
    aria-expanded={isOpen && !folded}
    class={[
      "relative grid h-[66px] cursor-pointer grid-cols-[36px_minmax(0,1fr)_auto] items-center gap-x-3.5 rounded-xl px-3.5 transition-colors",
      isOpen && openId === null
        ? "bg-raised shadow-[inset_0_1px_0_var(--color-hi)]"
        : "hover:bg-raised/60",
    ]}
    onclick={() => openSeriesRow(key)}
    onkeydown={(event) => event.key === "Enter" && openSeriesRow(key)}
    tabindex="0"
  >
    <Thumb book poster={first?.poster ?? null} selectable={false} label={name} />
    <div class="min-w-0">
      <div class="truncate text-[16px] font-semibold tracking-[-0.01em]">
        {name}{#if seriesBy(volumes)}<span class="ml-2 text-[14px] font-normal text-muted">
            {seriesBy(volumes)}
          </span>{/if}{#if format}<span class="tag ml-2">{format}</span>{/if}
      </div>
      <div class="mt-[3px] truncate text-[13px] text-muted">{seriesNote(volumes)}</div>
    </div>
    {@render status(leastSure(volumes))}
  </div>
  {#if isOpen && !folded}
    <!-- The volumes of the open series, under its row: a click opens one. -->
    <div class="mt-0.5 mb-2 ml-16 grid">
      {#each volumes as row (row.id)}
        {@const title = volumeTitle(row)}
        <button
          type="button"
          class={[
            "grid cursor-pointer grid-cols-[62px_minmax(0,1fr)_auto] items-baseline gap-3 rounded-[7px] border-t border-line px-1.5 py-[7px] text-left",
            row.id === openId ? "bg-raised" : "hover:bg-raised/60",
          ]}
          aria-current={row.id === openId ? "true" : undefined}
          onclick={() => openRow(row)}
        >
          <span class="font-mono text-[12.5px] text-faint">{volumeCode(row)}</span>
          <span class="min-w-0">
            <span class={["block truncate text-[14px]", !title && "text-faint"]}>
              {title || t("batch_untitled", "untitled")}
            </span>
            <span class="mt-0.5 block truncate font-mono text-[11.5px] text-faint">
              {t("web_was", "was {name}", { name: row.files[0]?.name ?? "" })}
            </span>
          </span>
          {#if statusOf(row) === "ok"}
            <span class="text-[12.5px] text-faint">
              {seriesSourceText(row.series?.source ?? "")}
            </span>
          {:else if row.status === "missing" && !row.kind_pending}
            <span class="text-[12.5px] text-caution">{t("web_status_not_found", "not found")}</span>
          {:else}
            <span class="text-[12.5px] text-accent-text">{t("web_status_to_pick", "to pick")}</span>
          {/if}
        </button>
      {/each}
    </div>
  {/if}
{/snippet}

{#snippet status(row: Row)}
  {#if row.folder_pending}
    <span class="text-[12.5px] text-accent-text">
      {t("web_status_folder_to_pick", "folder to pick")}
    </span>
  {:else if row.language_pending}
    <span class="text-[12.5px] text-accent-text">
      {t("web_status_language_to_pick", "language to pick")}
    </span>
  {:else if row.kind_pending}
    <span class="flex items-center gap-2.5 text-[12.5px] text-accent-text">
      {t("web_status_to_pick", "to pick")}
      <Gauge notches={row.status === "ok" ? 2 : 0} />
    </span>
  {:else if row.status === "ok" && copiesStatus(row)}
    <span
      class={[
        "flex items-center gap-2.5 text-[12.5px]",
        copiesStatus(row) === "left" ? "text-faint" : "text-accent-text",
      ]}
    >
      {copiesWord(row)}
      <Gauge notches={readyNotches(row)} />
    </span>
  {:else if row.status === "ok"}
    <Gauge notches={readyNotches(row)} />
  {:else if row.status === "ambiguous"}
    <span class="flex items-center gap-2.5 text-[12.5px] text-accent-text">
      {t("web_status_to_pick", "to pick")}
      <Gauge notches={2} />
    </span>
  {:else if row.status === "missing"}
    <span class="flex items-center gap-2.5 text-[12.5px] text-caution">
      {t("web_status_not_found", "not found")}
      <Gauge notches={0} />
    </span>
  {:else}
    <span class="text-[12.5px] text-faint">{t("web_status_pending", "not searched yet")}</span>
  {/if}
{/snippet}

{#if rows !== null && !rows.length && !rename}
  <!-- Nothing to sort: the empty screen, centered. -->
  <div class="flex h-full flex-col items-center justify-center px-[120px] pb-10 text-center">
    <div class="relative mb-[18px] h-[190px] w-[270px]" aria-hidden="true">
      {#each [0, 1, 2] as i (i)}
        <div
          class="absolute top-3.5 h-[150px] w-[110px] rounded-xl bg-linear-135 from-key to-surface shadow-[inset_0_0_0_1px_var(--color-line),0_20px_40px_rgb(0_0_0/0.3)]"
          style:left="{i * 80}px"
          style:transform="rotate({(i - 1) * 8}deg) translateY({i === 1 ? 0 : 14}px)"
          style:z-index={i === 1 ? 3 : 1}
        ></div>
      {/each}
    </div>
    <h1 class="m-0 text-[52px] leading-[1.04] font-[650] tracking-[-0.04em]">
      {t(`web_title_no_${mediaType}`, "No movie to sort")}<span class="text-muted">.</span>
    </h1>
    <p class="mt-3 max-w-[640px] text-[16px] leading-[1.45] text-muted">
      {t(
        `web_empty_${mediaType}`,
        "The movies of {sources} show here after an analysis. S.O.K finds their title, year and poster, then puts each one in its place.",
        { sources: sourcesText },
      )}
    </p>
    {#if error}<p class="mt-3 text-[14px] text-danger" role="alert">{error}</p>{/if}
    <div class="mt-[26px] flex justify-center gap-2.5">
      {#if analysis.running}
        <button type="button" class="key" disabled>{t("web_analyzing", "Analyzing…")}</button>
      {:else}
        <button type="button" class="key key-primary" onclick={analyze}>
          {t("web_analyze", "Analyze")}
        </button>
      {/if}
      <a class="key" href="{SITE_URL}/guide" target="_blank" rel="noopener">
        {t("web_how_it_works", "How it works")}
      </a>
    </div>
    {#if games}
      <p class="label mt-[34px]">
        {tn("web_n_consoles", CONSOLES.length, "{n} console recognized", "{n} consoles recognized")}
      </p>
      <div class="mt-3 flex max-w-[560px] flex-wrap justify-center gap-1.5">
        {#each CONSOLES as name (name)}
          <span class="tag px-[7px] py-[3px]">{name}</span>
        {/each}
      </div>
    {/if}
  </div>
{:else}
  <Split open={sceneOpen} onclose={() => (sceneOpen = false)}>
    <div class="mb-2 text-[11px] leading-4 font-semibold tracking-[0.08em] text-faint uppercase">
      {#if scan?.finished}
        {t("web_analyzed_at", "Analyzed at {time}", { time: time(scan.finished) })}
      {/if}
      {#if watch.status?.enabled}
        · {t("web_auto_every", "automatic sorting every {minutes} min", {
          minutes: watch.status.minutes,
        })}
      {/if}
    </div>
    <h1 class="m-0 text-[50px] leading-[1.04] font-[650] tracking-[-0.04em]">
      {#if renaming}
        {t("web_title_renaming", "Putting away")}<span class="text-muted">…</span>
      {:else if rows?.length}
        {tn(`web_title_${mediaType}`, units(rows), "{n} movie", "{n} movies")}
        <span class="text-muted">{t("web_title_to_sort", "to sort.")}</span>
      {:else}
        {t(`web_title_no_${mediaType}`, "No movie to sort")}<span class="text-muted">.</span>
      {/if}
    </h1>
    <p class="mt-3 text-[15px] leading-[1.45] text-muted">
      {#if renaming && rename?.progress?.total}
        {t("web_putting_away_progress", "Putting away… {done} / {total}", {
          done: rename.progress.done,
          total: rename.progress.total,
        })}
      {:else if rows?.length}
        {#if episodic}
          {tn("web_in_series", rows.length, "In {n} series.", "In {n} series.")}
        {:else if music}
          {tn(
            "web_in_albums",
            rows.filter((row) => row.kind === "album").length,
            "In {n} album.",
            "In {n} albums.",
          )}
          {#if rows.some((row) => row.kind === "track")}
            {tn(
              "web_single_tracks",
              rows.filter((row) => row.kind === "track").length,
              "And {n} single track.",
              "And {n} single tracks.",
            )}
          {/if}
        {:else}
          {t("web_found_in", "Found in {sources}.", { sources: sourcesText })}
        {/if}
        {#if count("ok")}<b class="font-medium text-ink">
            {tn("web_n_ready", count("ok"), "{n} recognized", "{n} recognized")}
          </b>{/if}{#if count("ambiguous")}{count("ok") ? ", " : ""}{tn(
            "web_n_wait_you",
            count("ambiguous"),
            "{n} waits for you",
            "{n} wait for you",
          )}{/if}{#if count("missing")}{count("ok") || count("ambiguous") ? ", " : ""}{tn(
            "web_n_not_found",
            count("missing"),
            "{n} not found",
            "{n} not found",
          )}{/if}.
      {:else}
        {t("web_empty_media", "The files of {sources} show here after an analysis.", {
          sources: sourcesText,
        })}
      {/if}
    </p>
    {#if error}<p class="mt-3 text-[14px] text-danger" role="alert">{error}</p>{/if}

    {#if rows?.length}
      <div
        class="mt-[22px] mb-2.5 flex items-baseline gap-5 text-[14px] font-semibold whitespace-nowrap text-faint max-[699px]:gap-4"
      >
        {#each FILTERS as [value, label] (value)}
          {@const n = value === "all" ? units(rows) : count(value)}
          <button
            type="button"
            class={["cursor-pointer", filter === value ? "text-ink" : "hover:text-muted"]}
            aria-pressed={filter === value}
            onclick={() => (filter = value)}
          >
            {label}<small class="ml-1 font-mono text-[11.5px] font-medium">{n}</small>
          </button>
        {/each}
        {#if picking}
          <button
            type="button"
            class="key key-sm -my-2 ml-auto max-[699px]:hidden"
            onclick={endPicking}
          >
            {t("web_done", "Done")}
          </button>
        {/if}
      </div>

      {#if music}
        <!-- The music: a grid of covers. -->
        <div
          class="-mx-2.5 grid grid-cols-4 content-start gap-1 pt-0.5 max-[999px]:grid-cols-3 max-[699px]:grid-cols-2"
        >
          {#each shown as row (row.id)}
            {@const isChosen = chosen.includes(row.id)}
            {@const match = matchOf(row)}
            <div
              role="button"
              tabindex="0"
              aria-current={row.id === openId && !picking ? "true" : undefined}
              class={[
                "min-w-0 cursor-pointer rounded-[14px] p-2.5 transition-colors",
                isChosen
                  ? "bg-accent-soft"
                  : row.id === openId && !picking
                    ? "bg-raised shadow-[inset_0_1px_0_var(--color-hi)]"
                    : "hover:bg-raised/60",
              ]}
              onclick={(event) => click(row, event)}
              onkeydown={(event) => event.key === "Enter" && openRow(row)}
              use:longpress={() => statusOf(row) === "ok" && mark(row)}
            >
              <Thumb
                tile
                poster={match?.poster ?? null}
                chosen={isChosen}
                marks={picking}
                selectable={statusOf(row) === "ok"}
                label={t("web_choose_row", "Choose {title}", { title: titleOf(row) })}
                onmark={() => mark(row)}
              />
              <div
                class={[
                  "mt-2.5 truncate text-[14.5px] font-semibold",
                  row.status === "missing" && "text-caution",
                ]}
              >
                {row.status === "missing" ? t("web_unknown_title", "Unknown title") : titleOf(row)}
              </div>
              <div class="mt-0.5 truncate text-[12.5px] text-muted">
                {#if row.status === "ok"}
                  {match?.by ?? ""}{#if match?.year}{match?.by ? " · " : ""}<span
                      class="font-mono text-[12px] text-faint"
                    >
                      {match.year}
                    </span>{/if}
                {:else if row.status === "ambiguous"}
                  <span class="text-accent-text">{t("web_status_to_pick", "to pick")}</span>
                {:else}
                  {tn("web_n_tracks", row.files.length, "{n} track", "{n} tracks")}
                {/if}
              </div>
              {#if flacTile(row)}
                {@const [text, tone] = flacTile(row) ?? ["", "faint"]}
                <!-- Suspect FLAC, or read before they replace anything. -->
                <div
                  class={[
                    "mt-0.5 truncate text-[12.5px]",
                    tone === "caution" ? "text-caution" : "text-faint",
                  ]}
                >
                  {text}
                </div>
              {:else if row.status === "ok" && row.copies}
                <!-- An album the library has: its verdict, short. -->
                <div
                  class={[
                    "mt-0.5 truncate text-[12.5px]",
                    copiesStatus(row) === "replace" || copiesStatus(row) === "pick"
                      ? "text-accent-text"
                      : "text-faint",
                  ]}
                >
                  {tileVerdict(row)}
                </div>
              {/if}
            </div>
          {/each}
        </div>
      {:else}
        <div class="-mx-2.5 grid content-start gap-0.5">
          {#each items as item (item.kind === "row" ? item.row.id : item.key)}
            {#if item.kind === "series"}
              {@render seriesRow(item.key, item.name, item.rows)}
            {:else}
              {@const row = item.row}
              {@const isChosen = chosen.includes(row.id)}
              {@const match = matchOf(row)}
              <div
                role="button"
                aria-current={row.id === openId && !picking ? "true" : undefined}
                aria-expanded={episodic ? row.id === openId && !picking && !folded : undefined}
                class={[
                  "relative grid h-[66px] cursor-pointer grid-cols-[36px_minmax(0,1fr)_auto] items-center gap-x-3.5 rounded-xl px-3.5 transition-colors",
                  isChosen
                    ? "bg-accent-soft"
                    : row.id === openId && !picking
                      ? "bg-raised shadow-[inset_0_1px_0_var(--color-hi)]"
                      : "hover:bg-raised/60",
                ]}
                onclick={(event) => click(row, event)}
                onkeydown={(event) => event.key === "Enter" && openRow(row)}
                use:longpress={() => statusOf(row) === "ok" && mark(row)}
                tabindex="0"
              >
                <Thumb
                  book={books}
                  poster={match?.poster ?? null}
                  chosen={isChosen}
                  marks={picking}
                  selectable={statusOf(row) === "ok"}
                  label={t("web_choose_row", "Choose {title}", { title: titleOf(row) })}
                  onmark={() => mark(row)}
                />
                <div class="min-w-0">
                  <div
                    class={[
                      "truncate text-[16px] font-semibold tracking-[-0.01em]",
                      row.status === "missing" && "text-caution",
                    ]}
                  >
                    {row.status === "missing"
                      ? t("web_unknown_title", "Unknown title")
                      : titleOf(row)}
                    {#if books}
                      {#if match?.by}<span class="ml-2 text-[14px] font-normal text-muted">
                          {match.by}
                        </span>{/if}{#if formatOf(row.files[0])}<span class="tag ml-2">
                          {formatOf(row.files[0])}
                        </span>{/if}
                    {:else if games && platformOf(row)}<span class="tag ml-2"
                        >{platformOf(row)}</span
                      >
                    {:else if match?.year}<small
                        class="ml-2 font-mono text-[12.5px] font-normal text-faint"
                      >
                        {match.year}
                      </small>{/if}
                  </div>
                  {#if episodic}
                    <div class="mt-[3px] truncate text-[13px] text-faint">
                      {seasonLine(row)}{#if row.copies}<span class="text-muted"
                          >{` · ${packText(row)}`}</span
                        >{/if}
                    </div>
                  {:else if copiesText(row)}
                    {@const [line, ink] = copiesText(row) ?? ["", ""]}
                    <!-- "Better version · 1080p → 4K · was …" -->
                    <div class="mt-[3px] truncate text-[12.5px] text-muted">
                      {line}{#if ink}<span class="text-ink">{ink}</span>{/if}<span
                        class="font-mono text-[12px] text-faint"
                      >
                        · {was(row)}</span
                      >
                    </div>
                  {:else}
                    <div class="mt-[3px] truncate font-mono text-[12px] text-faint">{was(row)}</div>
                  {/if}
                </div>
                {@render status(row)}
              </div>
              {#if episodic && row.id === openId && !picking && !folded}
                <!-- The episodes of the open series, under its row. -->
                <div class="mt-0.5 mb-2 ml-16 grid">
                  {#each allEpisodes ? row.files : row.files.slice(0, EPISODES_SHOWN) as file (file.path)}
                    <div
                      class="grid grid-cols-[62px_minmax(0,1fr)] gap-3 border-t border-line py-[7px]"
                    >
                      <span class="font-mono text-[12.5px] text-faint">
                        {episodeCode(file) ?? "—"}
                      </span>
                      <div class="min-w-0">
                        <div class="truncate text-[14px]">{episodeTitle(file) ?? "—"}</div>
                        <div class="mt-0.5 truncate font-mono text-[11.5px] text-faint">
                          {t("web_was", "was {name}", { name: file.name })}
                        </div>
                      </div>
                    </div>
                  {/each}
                  <div
                    class="flex items-baseline justify-between gap-4 border-t border-line py-[7px]"
                  >
                    {#if !allEpisodes && row.files.length > EPISODES_SHOWN}
                      <button
                        type="button"
                        class="cursor-pointer text-left text-[13px] text-muted hover:text-ink"
                        onclick={() => (allEpisodes = true)}
                      >
                        {tn(
                          "web_more_episodes",
                          row.files.length - EPISODES_SHOWN,
                          "+ {n} other episode",
                          "+ {n} other episodes",
                        )}
                      </button>
                    {:else}
                      <span></span>
                    {/if}
                    <button
                      type="button"
                      class="cursor-pointer text-[13px] text-faint hover:text-ink"
                      onclick={() => (folded = true)}
                    >
                      {t("web_hide_episodes", "Hide the episodes")}
                    </button>
                  </div>
                </div>
              {/if}
            {/if}
          {:else}
            <p class="px-3.5 py-6 text-[14px] text-muted">
              {t("web_no_rows_filter", "No row with this status.")}
            </p>
          {/each}
        </div>
      {/if}
    {/if}

    <div class="flex-1"></div>
    {#if screen.phone && picking}
      <!-- The selection of a phone: a bar at the bottom. -->
      <div class="dock">
        <div
          class="grid grid-cols-[auto_minmax(0,1fr)] items-center gap-x-3.5 gap-y-2.5 rounded-[18px] bg-surface p-3 shadow-[inset_0_1px_0_var(--color-hi),0_0_0_1px_var(--color-line),0_20px_50px_var(--drop)]"
        >
          <div
            class="relative h-[54px]"
            style:width={`${36 + Math.max(0, Math.min(selection.length, 3) - 1) * 20}px`}
          >
            {#each selection.slice(0, 3) as row, i (row.id)}
              <img
                src={posterUrl(matchOf(row)?.poster ?? null) ?? ""}
                alt=""
                class="absolute top-0 h-[54px] w-9 rounded-[4px] bg-key object-cover shadow-[0_4px_10px_rgb(0_0_0/0.4),inset_0_0_0_1px_rgb(255_255_255/0.1)]"
                style:left={`${i * 20}px`}
                style:z-index={5 - i}
              />
            {/each}
          </div>
          <div class="min-w-0 text-[15px] font-semibold">
            {tn(
              `web_chosen_${mediaType}`,
              selection.length,
              "{n} movie chosen",
              "{n} movies chosen",
            )}
            <small class="mt-0.5 block text-[12px] font-normal text-muted">
              {t("web_touch_to_toggle", "Touch a row to add or remove it.")}
            </small>
          </div>
          <div class="col-span-2 flex gap-2">
            <button type="button" class="key" onclick={endPicking}>{t("web_done", "Done")}</button>
            <button
              type="button"
              class="key key-primary flex-1"
              disabled={!selection.length || renames.running}
              onclick={renameNow}
            >
              {t("web_rename_selection", "Put away the selection")}<span class="legend">
                {selection.length}
              </span>
            </button>
          </div>
        </div>
      </div>
    {:else}
      <div class="dock flex flex-wrap items-center gap-2.5 pt-4">
        {#if renaming}
          <button type="button" class="key" disabled>
            {t("web_putting_away", "Putting away…")}
          </button>
        {:else if selection.length}
          <button type="button" class="key key-primary" onclick={renameNow}>
            {t("web_rename_selection", "Put away the selection")}<span class="legend">
              {selection.length}
            </span>
          </button>
        {:else if rows?.length}
          <button
            type="button"
            class="key key-primary"
            disabled={!ready.length || renames.running}
            onclick={renameNow}
          >
            {t(`web_rename_all_${mediaType}`, "Put away the movies")}<span class="legend">
              {units(ready)}
            </span>
          </button>
        {/if}
      </div>
    {/if}
    {#if rows?.length}
      <p class="mt-3 text-[13px] text-muted max-[699px]:pb-4">
        {#if books && count("missing")}
          {tn(
            "web_books_missing_stay",
            count("missing"),
            "The book not recognized stays where it is.",
            "The {n} books not recognized stay where they are.",
          )}
        {/if}
        {modeNote}
      </p>
    {/if}

    {#snippet scene()}
      {#if rename && !renaming && rename.status !== "running"}
        <!-- The end of a rename. -->
        <div class="flex w-full flex-1 flex-col">
          <p class="label">{t("web_rename_over", "Put away")}</p>
          <p class="mt-2 text-[30px] leading-[34px] font-[650] tracking-[-0.035em]">
            {#if rename.status === "failed"}
              {t("web_rename_failed_short", "The rename failed")}<span class="text-muted">.</span>
            {:else}
              {tn(
                "web_files_put_away",
                rename.result?.renamed ?? 0,
                "{n} file put away",
                "{n} files put away",
              )}<span class="text-muted">.</span>
            {/if}
          </p>
          {#if rename.status === "failed"}
            <p class="mt-3 text-[14px] text-danger">
              {rename.error?.message ?? rename.error?.code}
            </p>
          {/if}
          {#if rename.result?.subtitles}
            <p class="mt-2 text-[14px] text-muted">
              {tn(
                "web_with_subtitles",
                rename.result.subtitles,
                "With {n} subtitle.",
                "With {n} subtitles.",
              )}
            </p>
          {/if}
          {#if rename.result?.languages}
            <p class="mt-2 text-[14px] text-muted">
              {tn(
                "web_languages_filled",
                rename.result.languages,
                "Track languages filled in for {n} video.",
                "Track languages filled in for {n} videos.",
              )}
            </p>
          {/if}
          {#if rename.result?.metadata}
            <p class="mt-2 text-[14px] text-muted">
              {tn(
                "web_metadata_written",
                rename.result.metadata,
                "Information written into {n} video.",
                "Information written into {n} videos.",
              )}
            </p>
          {/if}
          {#if rename.result?.metadata_warnings?.length}
            <p class="mt-2 text-[14px] text-caution">
              {tn(
                "web_metadata_failed",
                rename.result.metadata_warnings.length,
                "Information not written into {n} video: it is put away all the same.",
                "Information not written into {n} videos: they are put away all the same.",
              )}
            </p>
          {/if}
          {#if rename.result?.warnings?.length}
            <p class="mt-2 text-[14px] text-caution">
              {tn(
                "web_languages_failed",
                rename.result.warnings.length,
                "Track languages not written for {n} video: it is put away all the same.",
                "Track languages not written for {n} videos: they are put away all the same.",
              )}
            </p>
          {/if}
          {#if left.length}
            <p class="label mt-6 mb-2">
              {tn("web_left_in_place", left.length, "{n} left in place", "{n} left in place")}
            </p>
            {#each left as item (item.file)}
              <div class="border-t border-line py-2">
                <p class="truncate font-mono text-[12.5px]">{item.file.split("/").pop()}</p>
                <p class="mt-0.5 text-[12.5px] text-caution">{item.why}</p>
              </div>
            {/each}
          {/if}
          {#if undone === rename.id}
            <p class="mt-6 text-[14px] text-muted">
              {t(
                "web_rename_undone",
                "Undone: the files are back where they were. The next analysis shows them here again.",
              )}
            </p>
          {:else if askUndo}
            <p class="mt-6 text-[14px] text-muted">
              {tn(
                "web_undo_ask",
                rename.result?.renamed ?? 0,
                "Put this file back where it was?",
                "Put these {n} files back where they were?",
              )}
            </p>
            <div class="mt-3 flex gap-2.5">
              <button type="button" class="key key-sm key-primary" onclick={undoRename}>
                {t("web_undo_yes", "Yes, undo")}
              </button>
              <button type="button" class="key key-sm" onclick={() => (askUndo = false)}>
                {t("web_keep", "Keep")}
              </button>
            </div>
          {/if}
          {#if !askUndo}
            <div class="mt-6 flex flex-wrap gap-2.5">
              {#if rename.result?.operation && undone !== rename.id}
                <button type="button" class="key key-sm" onclick={() => (askUndo = true)}>
                  {t("web_undo_this", "Undo this")}
                </button>
              {/if}
              {#if rename.result?.renamed}
                <a href={href("/history")} onclick={follow} class="key key-sm">
                  {t("web_see_history_short", "See the history")}
                </a>
              {/if}
              <button type="button" class="key key-sm" onclick={() => (dismissed = rename.id)}>
                {t("web_close", "Close")}
              </button>
            </div>
          {/if}
        </div>
      {:else if selection.length}
        <!-- The covers chosen. -->
        <div class="mt-3.5"></div>
        <Fan posters={selection.map((row) => matchOf(row)?.poster ?? "").filter(Boolean)} />
        <p class="mt-6 text-center text-[30px] leading-[34px] font-[650] tracking-[-0.035em]">
          {tn(`web_chosen_${mediaType}`, selection.length, "{n} movie chosen", "{n} movies chosen")}
        </p>
        <div class="mt-[26px] w-full"><Facts facts={selectionFacts} /></div>
      {:else if open && view === "tracks" && open.track_languages}
        <!-- The tracks without a language, to give them one. -->
        <TrackLanguages
          title={titleOf(open)}
          subtitle={episodic ? seasonLine(open) : was(open)}
          languages={open.track_languages}
          codes={settings.data?.track_languages ?? []}
          pending={Boolean(open.language_pending)}
          onchoose={chooseLanguage}
          onforce={forceLanguages}
          onclose={() => (view = "scene")}
        />
      {:else if open && view === "pick"}
        <!-- What is it? The results, and a search. -->
        <div class="flex w-full flex-1 flex-col self-stretch">
          <p class="text-[30px] leading-[1.1] font-[650] tracking-[-0.035em]">
            {t(whichKey, "Which movie is it?")}
          </p>
          <p class="mt-2 truncate font-mono text-[12.5px] text-faint">{was(open)}</p>
          <form class="mt-[18px]" onsubmit={search}>
            <input
              class="field h-[42px] border-accent text-[15px]"
              bind:value={query}
              aria-label={t("web_search_title", "Search a title")}
            />
          </form>
          {#if searching}
            <p class="mt-4 text-[14px] text-muted">{t("searching", "Searching...")}</p>
          {:else if searchMessage}
            <p class="mt-4 text-[14px] text-muted">{searchMessage}</p>
          {:else if !open.candidates.length}
            <p class="mt-4 text-[14px] text-muted">
              {t(
                "web_pick_none",
                "Nothing found for “{query}”. Search another title, or leave the file where it is.",
                { query: open.query ?? "" },
              )}
            </p>
          {/if}
          <div class="-mx-2.5 mt-4 grid gap-0.5">
            {#each open.candidates as candidate, index (index)}
              <button
                type="button"
                class={[
                  "grid cursor-pointer grid-cols-[34px_minmax(0,1fr)_auto] items-center gap-3.5 rounded-[9px] px-2.5 py-2 text-left hover:bg-raised",
                  index === open.selected && "bg-raised",
                ]}
                onclick={() => pick(index)}
              >
                <Thumb poster={candidate.poster} selectable={false} label="" />
                <span class="min-w-0">
                  <span class="block truncate text-[15px] font-semibold">{candidate.title}</span>
                  <span class="mt-[3px] block font-mono text-[12px] text-muted">
                    {[candidate.year, candidate.by].filter(Boolean).join(" · ")}
                  </span>
                  {#if candidate.overview}
                    <span class="mt-1 line-clamp-2 text-[12.5px] leading-[1.4] text-faint">
                      {candidate.overview}
                    </span>
                  {/if}
                </span>
                {#if index === open.selected}
                  <span class="h-[18px] w-0.5 rounded-[1px] bg-accent"></span>
                {/if}
              </button>
            {/each}
          </div>
          <div class="flex-1"></div>
          {#if open.status === "ok"}
            <div class="flex justify-center pt-4">
              <button type="button" class="key key-sm" onclick={() => (view = "scene")}>
                {t("web_cancel", "Cancel")}
              </button>
            </div>
          {/if}
        </div>
      {:else if !open && seriesOpen}
        <!-- The scene of a series of books: its volumes stacked. -->
        {@const volumes = seriesOpen.rows}
        {@const covers = volumes
          .slice(0, 4)
          .map((row) => bigPosterUrl(matchOf(row)?.poster ?? null))}
        <div class="relative h-[285px]" style:width="{190 + (covers.length - 1) * 14}px">
          {#each covers as cover, i (i)}
            <div
              class="absolute top-0 h-[285px] w-[190px] rounded-[3px_8px_8px_3px] bg-raised bg-cover bg-center shadow-[0_30px_60px_var(--drop),inset_0_1px_0_rgb(255_255_255/0.25)]"
              style:left="{i * 14}px"
              style:top="{i * 3}px"
              style:height="{285 - i * 6}px"
              style:z-index={10 - i}
              style:filter={i ? `brightness(${1 - 0.15 * i})` : undefined}
              style:background-image={cover ? `url("${cover}")` : undefined}
            ></div>
          {/each}
        </div>
        <div
          class="mt-[18px] h-5 w-[200px] rounded-[50%] bg-[radial-gradient(closest-side,var(--drop),transparent)]"
        ></div>
        <p class="mt-[22px] text-center text-[30px] leading-[1.1] font-[650] tracking-[-0.035em]">
          {seriesOpen.name}
        </p>
        <p class="mt-2.5 text-center text-[14px] text-muted">
          {[
            seriesBy(volumes),
            tn("batch_series_of", volumes.length, "series of {n} volume", "series of {n} volumes"),
          ]
            .filter(Boolean)
            .join(" · ")}
        </p>
        <div class="mt-[18px] flex flex-wrap justify-center gap-1.5">
          {#each volumes as row (row.id)}
            <button
              type="button"
              class={[
                "cursor-pointer rounded-[7px] bg-raised px-2.5 py-[7px] font-mono text-[12px] shadow-[inset_0_1px_0_var(--color-hi)] hover:text-accent-text",
                statusOf(row) !== "ok" && "text-accent-text",
              ]}
              title={volumeTitle(row) || row.files[0]?.name}
              onclick={() => openRow(row)}
            >
              {volumeCode(row)}
            </button>
          {/each}
        </div>
        <div class="mt-[26px] w-full"><Facts facts={seriesFacts(volumes)} /></div>
        {#if volumes[0].files[0]?.new_name && folderOf(volumes[0])}
          <div class="mt-[22px] w-full">
            <p class="text-[13px] text-muted">{t("web_will_go_here", "Will be put here")}</p>
            <p class="mt-1.5 font-mono text-[13px] leading-[1.4] [overflow-wrap:anywhere]">
              {#each breakable(targetOf(volumes[0])) as part, i (i)}{part}<wbr />{/each}
            </p>
          </div>
        {/if}
      {:else if open}
        <!-- The scene of the open row. -->
        {@const match = matchOf(open)}
        {@const poster = bigPosterUrl(match?.poster ?? null)}
        <div
          class={[
            "shrink-0 rounded-xl bg-raised bg-cover bg-center shadow-[0_30px_60px_var(--drop),inset_0_1px_0_rgb(255_255_255/0.25)]",
            music ? "size-[240px]" : "h-[285px] w-[190px]",
            books && "rounded-[3px_8px_8px_3px]",
          ]}
          style:background-image={poster ? `url("${poster}")` : undefined}
        ></div>
        <div
          class={[
            "mt-[18px] h-5 rounded-[50%] bg-[radial-gradient(closest-side,var(--drop),transparent)]",
            music ? "w-[210px]" : "w-[170px]",
          ]}
        ></div>
        {#if episodic}
          <p class="mt-[22px] text-center text-[15px] text-muted">
            {[t("web_series", "Series"), match?.year].filter(Boolean).join(" · ")}
          </p>
          <p class="mt-1 text-center text-[30px] leading-[1.1] font-[650] tracking-[-0.035em]">
            {titleOf(open)}
          </p>
          <p class="mt-2.5 text-center text-[14px] text-muted">
            {seasonLine(open)} · {tn(
              "web_titles_found",
              open.files.filter((file) => episodeTitle(file)).length,
              "{n} title found",
              "{n} titles found",
            )}
          </p>
          <div class="mt-[18px] grid w-full grid-cols-7 gap-1.5">
            {#each open.files as file (file.path)}
              {@const code = episodeCode(file)}
              <span
                class={[
                  "rounded-[7px] bg-raised py-[7px] text-center font-mono text-[12px] shadow-[inset_0_1px_0_var(--color-hi)]",
                  !episodeTitle(file) && "text-faint",
                ]}
                title={episodeTitle(file) ?? file.name}
              >
                {code ? (seasonsOf(open).length > 1 ? code : code.slice(3)) : "?"}
              </span>
            {/each}
          </div>
          {#if open.copies}
            <!-- The episodes of a pack the library has, and what each is. -->
            <div class="mt-[18px] grid w-full">
              {#each open.files as file, i (file.path)}
                {@const [text, tone] = episodeVerdict(open.copies.files[i] ?? null)}
                <div
                  class="grid grid-cols-[52px_minmax(0,1fr)_auto] gap-3 border-t border-line py-[7px] text-[14px]"
                >
                  <span class="font-mono text-[12.5px] text-faint">
                    {episodeCode(file)?.slice(3) ?? "—"}
                  </span>
                  <span class="truncate">{episodeTitle(file) ?? file.name}</span>
                  <span
                    class={[
                      "font-mono text-[12.5px]",
                      tone === "accent"
                        ? "text-accent-text"
                        : tone === "faint"
                          ? "text-faint"
                          : "text-ink",
                    ]}
                  >
                    {text}
                  </span>
                </div>
              {/each}
            </div>
            {#if packFacts.length}
              <div class="mt-[18px] w-full"><Facts facts={packFacts} /></div>
            {/if}
          {/if}
          {#if open.language_pending}{@render languageQuestion(open)}{/if}
          {@const tracks = trackFacts(open)}
          {#if tracks.length}
            <div class="mt-[22px] w-full"><Facts facts={tracks} /></div>
          {/if}
        {:else if music}
          <p class="mt-[26px] text-center text-[30px] leading-[1.1] font-[650] tracking-[-0.035em]">
            {titleOf(open)}
          </p>
          <p class="mt-1.5 text-center text-[15px] text-muted">
            {[
              match?.by,
              match?.year,
              tn("web_n_tracks", open.files.length, "{n} track", "{n} tracks"),
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
          {@const verdict = rowVerdict(open)}
          {#if verdict}
            <!-- An album or a track the library has: its before / after
                 instead of its tracks. -->
            <div class="mt-[26px] w-full"><CompareTable {verdict} /></div>
            {#if open.flac?.suspect.length}{@render suspectList(open.flac)}{/if}
            {#if packFacts.length}
              <div class="mt-[18px] w-full"><Facts facts={packFacts} /></div>
            {/if}
          {:else if open.flac?.suspect.length}
            <!-- The suspect tracks instead of the tracks. -->
            {@render suspectList(open.flac)}
          {:else if openTags}
            <!-- What S.O.K writes into the tracks (music_write_tags). -->
            <div class="mt-[26px] w-full"><TagsTable table={tracksTable(openTags)} /></div>
          {:else}
            <div class="mt-[18px] grid w-full">
              {#each open.files.slice(0, TRACKS_SHOWN) as file (file.path)}
                {@const track = trackOf(file)}
                <div
                  class="grid grid-cols-[30px_minmax(0,1fr)] gap-2 border-t border-line py-[7px] text-[14px]"
                >
                  <span class="font-mono text-[12.5px] text-faint">{track.number ?? "·"}</span>
                  <span class="truncate">{track.title}</span>
                </div>
              {/each}
              {#if open.files.length > TRACKS_SHOWN}
                <div class="border-t border-line py-[7px] text-[13px] text-muted">
                  {tn(
                    "web_more_tracks",
                    open.files.length - TRACKS_SHOWN,
                    "+ {n} track",
                    "+ {n} tracks",
                  )}
                </div>
              {/if}
            </div>
          {/if}
          {#if flacNote(open)}
            {@const [before, bold, after] = boldParts(flacNote(open))}
            <p class="mt-4 w-full text-[13px] leading-normal text-muted">
              {before}<b class="font-medium text-ink">{bold}</b>{after}
            </p>
          {/if}
        {:else}
          <p class="mt-[26px] text-center text-[30px] leading-[1.1] font-[650] tracking-[-0.035em]">
            {titleOf(open)}
          </p>
          {#if comicLine(open)}
            <p class="mt-1.5 text-center text-[15px] text-muted">{comicLine(open)}</p>
          {:else if match?.year || match?.by}
            <p class="mt-1.5 text-center text-[15px] text-muted">
              {[match?.year, match?.by].filter(Boolean).join(" · ")}
            </p>
          {/if}
          {#if open.language_pending}{@render languageQuestion(open)}{/if}
          {#if copiesPlace && open.copies?.files[0]}
            <!-- The before / after of a movie the library has. -->
            <div class="mt-[26px] w-full"><CompareTable verdict={open.copies.files[0]} /></div>
            {#if copiesFacts.length}
              <div class="mt-[18px] w-full"><Facts facts={copiesFacts} /></div>
            {/if}
          {:else if openSheet && openSheet.state !== "cannot"}
            <!-- What S.O.K writes into the sheet (book_write_series). -->
            <div class="mt-[26px] w-full"><TagsTable table={sheetTable(openSheet)} /></div>
            <div class="mt-[18px] w-full"><Facts {facts} /></div>
          {:else}
            <div class="mt-[26px] w-full">
              <Facts
                facts={openSheet
                  ? [
                      ...facts,
                      {
                        label: t("sheet_in_file", "In the file"),
                        value: sheetStateText(openSheet),
                      },
                    ]
                  : facts}
              />
            </div>
          {/if}
          {#if match?.from_file}
            {@const [before, bold, after] = boldParts(
              t(
                "batch_comic_from_file",
                "No database knows it. <b>The file is enough to put it away</b>; check the title first.",
              ),
            )}
            <!-- A comic no service knows: the file is enough. -->
            <p class="mt-3 w-full text-[13px] leading-normal text-muted">
              {before}<b class="font-medium text-ink">{bold}</b>{after}
            </p>
          {/if}
        {/if}
        {@const existing = existingFolder(open)}
        {#if episodic && open.series_folder && (open.folder_pending || askFolder)}
          <!-- The series has folders already: which one? -->
          {@const found = open.series_folder}
          <div class="mt-6 w-full">
            <p class="text-[17px] font-semibold tracking-[-0.01em]">
              {t("web_which_folder", "Which folder?")}
            </p>
            <p class="mt-1 text-[13.5px] text-muted">
              {found.matches.length > 1
                ? t("web_folders_exist", "{title} already has several folders in your series.", {
                    title: titleOf(open),
                  })
                : t("web_folder_exists", "{title} already has a folder in your series.", {
                    title: titleOf(open),
                  })}
            </p>
            <div class="mt-3.5 grid gap-0.5">
              {#each [...found.matches.map( (match, index) => ({ index, match }) ), null] as option (option?.index ?? "new")}
                {@const value = option ? option.index : "new"}
                {@const on = !open.folder_pending && found.chosen === value}
                <button
                  type="button"
                  class={[
                    "group grid cursor-pointer grid-cols-[14px_minmax(0,1fr)] items-start gap-3 rounded-[9px] px-3 py-2.5 text-left hover:bg-raised hover:shadow-[inset_0_1px_0_var(--color-hi)]",
                    !option &&
                      "mt-1.5 rounded-t-none border-t border-dotted border-line-strong pt-3.5",
                  ]}
                  aria-pressed={on}
                  onclick={() => chooseFolder(value)}
                >
                  <span
                    class={[
                      "mt-[3px] size-3 rounded-full",
                      on
                        ? "bg-accent"
                        : "shadow-[inset_0_0_0_1.5px_var(--color-line-strong)] group-hover:shadow-[inset_0_0_0_1.5px_var(--color-accent)]",
                    ]}
                  ></span>
                  <span class="min-w-0">
                    <span
                      class={[
                        "block font-mono text-[13px] leading-[1.4] [overflow-wrap:anywhere]",
                        option ? "text-ink" : "text-muted",
                      ]}
                    >
                      {#if option}
                        {#each breakable(`${option.match.path}/`) as part, i (i)}{part}<wbr
                          />{/each}
                      {:else}
                        {#each breakable(`${folderOf(open)}/${titleOf(open)}/`) as part, i (i)}{part}<wbr
                          />{/each}
                      {/if}
                    </span>
                    <span class="mt-[3px] block text-[12.5px] text-muted">
                      {option ? contentOf(option.match) : t("web_new_folder", "New folder")}
                    </span>
                  </span>
                </button>
              {/each}
            </div>
          </div>
        {:else if copiesPlace}
          <!-- A movie the library has: where its old copy is, or goes. -->
          <div class="mt-[22px] w-full">
            {#if copiesPlace.note}
              {@const [before, bold, after] = boldParts(copiesPlace.note)}
              <p class="mb-3.5 text-[13px] leading-normal text-muted">
                {before}<b class="font-medium text-ink">{bold}</b>{after}
              </p>
            {/if}
            <p class="text-[13px] text-muted">{copiesPlace.label}</p>
            <p class="mt-1.5 font-mono text-[13px] leading-[1.4] [overflow-wrap:anywhere]">
              {#each breakable(copiesPlace.path) as part, i (i)}{part}<wbr />{/each}
            </p>
          </div>
        {:else if open.files[0]?.new_name && folderOf(open)}
          <div class="mt-[22px] w-full">
            <p class="text-[13px] text-muted">{t("web_will_go_here", "Will be put here")}</p>
            <p class="mt-1.5 font-mono text-[13px] leading-[1.4] [overflow-wrap:anywhere]">
              {#if existing && targetOf(open).startsWith(`${existing.path}/`)}
                <span class="text-ink">
                  {#each breakable(`${existing.path}/`) as part, i (i)}{part}<wbr />{/each}
                </span><span class="text-faint">
                  {#each breakable(targetOf(open).slice(existing.path.length + 1)) as part, i (i)}{part}<wbr
                    />{/each}
                </span>
              {:else}
                {#each breakable(targetOf(open)) as part, i (i)}{part}<wbr />{/each}
              {/if}
            </p>
            {#if existing}
              <p class="mt-2 text-[12.5px] text-muted">{foundText(existing, open)}</p>
            {/if}
            {#if episodic && open.series_folder}
              <button
                type="button"
                class="mt-2 cursor-pointer text-[12.5px] text-accent-text underline decoration-dotted underline-offset-[3px]"
                onclick={() => (askFolder = true)}
              >
                {t("web_change_folder", "Change folder")}
              </button>
            {/if}
            {#if destinations.length > 1 && !existing && !comicsFolder(open)}
              <div class="mt-2.5 flex flex-wrap gap-3.5 font-mono text-[13px] text-faint">
                {#each destinations as folder, index (folder)}
                  {@const on =
                    index === (open.destination < destinations.length ? open.destination : 0)}
                  <button
                    type="button"
                    class={[
                      "flex cursor-pointer items-center",
                      on ? "text-ink" : "hover:text-muted",
                    ]}
                    aria-pressed={on}
                    onclick={() => choose(index)}
                  >
                    {#if on}<span class="mr-[7px] size-1.5 rounded-full bg-accent"></span>{/if}
                    {folder}
                  </button>
                {/each}
              </div>
            {/if}
          </div>
        {/if}
        <div class="mt-6 flex flex-wrap justify-center gap-2.5">
          {#if open.copies && open.status === "ok"}
            {@const copies = open.copies}
            <!-- A copy the library has: Replace it, or keep it after all. -->
            <button type="button" class="key key-sm" onclick={() => setReplace(!copies.replace)}>
              {copies.replace
                ? t("copies_keep_old", "Keep the old one")
                : copies.state === "better" || copies.state === "unsure"
                  ? t("copies_replace", "Replace")
                  : t("copies_replace_anyway", "Replace anyway")}
            </button>
          {/if}
          <button type="button" class="key key-sm" onclick={() => openPicker(open)}>
            {t("web_not_it", "That's not it")}
          </button>
          {#if open.pdf}
            <!-- A PDF: a comic or a book? Both while it waits (only images). -->
            {#if open.kind_pending || !isComic(open.files[0])}
              <button type="button" class="key key-sm" onclick={() => setPdfKind("comic")}>
                {t("batch_is_comic", "It's a comic")}
              </button>
            {/if}
            {#if open.kind_pending || isComic(open.files[0])}
              <button type="button" class="key key-sm" onclick={() => setPdfKind("book")}>
                {t("batch_is_book", "It's a book")}
              </button>
            {/if}
          {/if}
        </div>
      {/if}
    {/snippet}
  </Split>
{/if}
