<script lang="ts">
  // The check of the library: what it found in the destination folders
  // (duplicates, names, seasons, missing episodes and tracks, empty
  // folders), by media type, and what to do with it. Nothing moves before
  // "Fix"; a fix is one operation of the history, which undoes it. The
  // scene shows the point open: the copy to keep, the name proposed, what
  // a series lacks, the series to identify.
  import { onMount } from "svelte";

  import Split from "../components/layout/Split.svelte";
  import Facts, { type Fact } from "../components/scene/Facts.svelte";
  import { ApiError } from "../lib/api";
  import { posterColor } from "../lib/color";
  import { sizeText } from "../lib/disks";
  import { errorText } from "../lib/errors";
  import { i18n, t, tn } from "../lib/i18n.svelte";
  import {
    checkedWhen,
    countFacts,
    chooseIdentity,
    fixFindings,
    leaveFinding,
    library,
    loadLibrary,
    startCheck,
    stopCheck,
    type FlacClue,
    type Finding,
    type FixResult,
    type MissingEpisode,
    type MissingTrack,
  } from "../lib/library.svelte";
  import { setLight } from "../lib/light.svelte";
  import { MEDIA_PAGES } from "../lib/pages";
  import { follow, hold, href } from "../lib/router.svelte";
  import { bigPosterUrl, posterUrl } from "../lib/rows";
  import { refreshSummary } from "../lib/scan.svelte";
  import { loadSettings, settings } from "../lib/settings.svelte";

  type Status = "ready" | "pick" | "ident" | "info" | "left";
  type Filter = "all" | Status;

  let filter = $state<Filter>("all");
  let openId = $state<string | null>(null);
  let sceneOpen = $state(false);
  // The copy kept of each duplicate, when the user changed it.
  let keep = $state<Record<string, number>>({});
  let error = $state("");
  let busy = $state(false);
  // The last "Fix", shown until the next check.
  let done = $state<{ result: FixResult; findings: Finding[]; at: string } | null>(null);

  const summary = $derived(library.summary);
  const report = $derived(summary?.report ?? null);
  const running = $derived(summary?.running ?? null);
  const findings = $derived(report?.findings ?? []);

  onMount(() => {
    const release = hold();
    loadLibrary()
      .catch((exc) => (error = errorText(exc)))
      .finally(release);
    if (!settings.data) loadSettings().catch(() => {});
    return () => setLight(null);
  });

  // A new check forgets the last fix.
  $effect(() => {
    if (running) done = null;
  });

  // ------------------------------------------------------------ Status

  function keptOf(finding: Finding): number | null {
    return keep[finding.id] ?? finding.details.keep ?? null;
  }

  function statusOf(finding: Finding): Status {
    if (finding.left) return "left";
    if (finding.kind === "unidentified") return "ident";
    if (finding.kind === "duplicate") return keptOf(finding) === null ? "pick" : "ready";
    return finding.ready ? "ready" : "info";
  }

  const shown = $derived(findings.filter((f) => statusOf(f) !== "left"));
  const count = (status: Status) => findings.filter((f) => statusOf(f) === status).length;
  const visible = $derived(
    done
      ? shown.filter((f) => statusOf(f) !== "ready")
      : findings.filter((f) =>
          filter === "all" ? statusOf(f) !== "left" : statusOf(f) === filter,
        ),
  );
  const ready = $derived(shown.filter((f) => statusOf(f) === "ready"));

  // The FLAC step reads the sound of the lossless tracks (find_suspect_flac).
  const flacStep = $derived(settings.data?.settings.find_suspect_flac !== false);
  const steps = $derived([
    ["purge", t("web_library_step_trash", "Trash")],
    ["read", t("web_library_step_folders", "Folders")],
    ...(flacStep ? [["flac", t("web_library_step_flac", "FLAC")]] : []),
    ["online", t("web_library_step_online", "Online")],
  ]);
  const measured = (phase: string) => phase === "online" || phase === "flac";
  const open = $derived(
    findings.find((f) => f.id === openId) ?? (done ? null : (visible[0] ?? null)),
  );

  // The light of the scene: the poster of the point open.
  $effect(() => {
    const url = bigPosterUrl(open?.details.poster ?? null);
    if (!url) {
      setLight(null);
      return;
    }
    posterColor(url).then((color) => setLight(color ?? "251, 96, 72"));
  });

  function openFinding(finding: Finding) {
    openId = finding.id;
    sceneOpen = true;
    error = "";
  }

  // ------------------------------------------------------------ Actions

  async function check() {
    error = "";
    try {
      await startCheck();
    } catch (exc) {
      error =
        exc instanceof ApiError && exc.code === "already_running"
          ? t("web_library_already_running", "The library is already being checked.")
          : exc instanceof ApiError && exc.code === "no_destination"
            ? t("web_library_no_destination", "Add a destination folder in the settings first.")
            : errorText(exc);
    }
  }

  async function stop() {
    await stopCheck().catch(() => {});
  }

  async function fix() {
    if (!ready.length || busy) return;
    busy = true;
    error = "";
    const fixing = ready;
    try {
      const result = await fixFindings(
        fixing.map((f) => f.id),
        Object.fromEntries(fixing.map((f) => [f.id, keptOf(f)]).filter(([, k]) => k !== null)),
      );
      done = { result, findings: fixing, at: new Date().toISOString() };
      openId = null;
      keep = {};
      refreshSummary().catch(() => {});
    } catch (exc) {
      error = errorText(exc);
    } finally {
      busy = false;
    }
  }

  async function leave(finding: Finding, left = true) {
    error = "";
    try {
      await leaveFinding(finding.id, left);
      if (left && filter !== "left") {
        openId = visible.find((f) => f.id !== finding.id)?.id ?? null;
      }
    } catch (exc) {
      error = errorText(exc);
    }
  }

  async function choose(finding: Finding, candidate: number | null) {
    if (busy) return;
    busy = true;
    error = "";
    try {
      await chooseIdentity(finding.id, candidate);
      // The point became what the series or album lacks, or went.
      const again = findings.find(
        (f) => f.folder === finding.folder && f.media_type === finding.media_type,
      );
      openId = again?.id ?? null;
    } catch (exc) {
      error = errorText(exc);
    } finally {
      busy = false;
    }
  }

  // Cmd/Ctrl-Enter fixes, as the primary key of the media screens.
  $effect(() => {
    const press = (event: KeyboardEvent) => {
      if (event.key === "Enter" && (event.metaKey || event.ctrlKey) && !running && !done) {
        event.preventDefault();
        fix();
      }
    };
    window.addEventListener("keydown", press);
    return () => window.removeEventListener("keydown", press);
  });

  // ------------------------------------------------------------ Texts

  const TYPE_NAMES = $derived(
    Object.fromEntries(MEDIA_PAGES.map((p) => [p.mediaType!, t(p.key, p.english)])),
  );

  function time(value: string): string {
    return new Intl.DateTimeFormat(i18n.language, { timeStyle: "short" }).format(new Date(value));
  }

  function day(value: string): string {
    return new Intl.DateTimeFormat(i18n.language, { day: "numeric", month: "short" }).format(
      new Date(value),
    );
  }

  /** The next weekly check: local time of the server, "Monday at 04:00". */
  function nextText(value: string): string {
    const date = new Date(value);
    if (date.getTime() <= Date.now()) return t("web_library_next_tonight", "tonight");
    const weekday = new Intl.DateTimeFormat(i18n.language, { weekday: "long" }).format(date);
    return t("web_library_next_at", "{day} at {time}", {
      day: weekday,
      time: new Intl.DateTimeFormat(i18n.language, { timeStyle: "short" }).format(date),
    });
  }

  const name = (path: string) => path.split("/").pop() ?? path;
  const parent = (path: string) => path.split("/").slice(0, -1).join("/");
  const stem = (path: string) => name(path).replace(/\.[A-Za-z0-9]{2,4}$/, "");

  function files(n: number): string {
    return tn("web_n_files", n, "{n} file", "{n} files");
  }

  /** The words of an action, at the end of a row. */
  function actText(finding: Finding): string {
    switch (statusOf(finding)) {
      case "left":
        return t("web_library_act_left", "Left");
      case "pick":
        return t("web_library_act_pick", "To pick");
      case "ident":
        return t("web_library_act_ident", "To identify");
      case "info":
        return t("web_library_act_info", "For info");
    }
    switch (finding.kind) {
      case "name_format":
        return t("web_library_act_rename", "Rename");
      case "wrong_season_folder":
        return t("web_library_act_move", "Move");
      case "empty_folder":
        return t("web_library_act_delete", "Delete");
      default:
        return t("web_library_act_trash", "To the trash");
    }
  }

  function rowTitle(finding: Finding): string {
    if (finding.kind === "name_format" && finding.target) return stem(finding.target);
    if (finding.kind === "wrong_season_folder" || finding.kind === "name_format") {
      return stem(finding.title);
    }
    if (finding.folder && isFolderKind(finding)) {
      // "Lost/Season 1": a season folder says nothing without its series.
      return /^(season|saison|staffel|temporada|stagione|sezon|сезон|s)\s*\d+$/i.test(
        name(finding.folder),
      )
        ? `${name(parent(finding.folder))}/${name(finding.folder)}`
        : name(finding.folder);
    }
    return finding.title;
  }

  function seasonWord(n: number): string {
    return t("web_library_season", "Season {n}", { n });
  }

  /** Why a track is a suspect FLAC: "highs cut at 16.4 kHz", "MP3 encoder traces". */
  function clueText(clue: FlacClue): string {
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

  /** The suspect copies of a duplicate, by path. */
  function suspectCopies(finding: Finding): Record<string, FlacClue> {
    const suspect = finding.details.suspect;
    return suspect && !Array.isArray(suspect) ? suspect : {};
  }

  /** The suspect tracks of a suspect_flac album. */
  function suspectTracks(finding: Finding): (FlacClue & { path: string })[] {
    const suspect = finding.details.suspect;
    return Array.isArray(suspect) ? suspect : [];
  }

  const TRACK_NUMBER = /^\s*(?:\d+-)?(\d{1,3})\b\s*[-._]?\s*/;

  /** The number of a track from its name: "04" for "04 - Inertia Creeps". */
  function trackCode(path: string): string {
    const found = TRACK_NUMBER.exec(name(path));
    return found ? found[1].padStart(2, "0") : "";
  }

  /** The name of a track without its number and extension: "Inertia Creeps". */
  function trackTitle(path: string): string {
    const bare = name(path).replace(/\.[^.]+$/, "");
    return bare.replace(TRACK_NUMBER, "") || bare;
  }

  function rowSub(finding: Finding): string {
    const d = finding.details;
    switch (finding.kind) {
      case "duplicate": {
        const kept = keptOf(finding);
        if (kept === null) {
          return tn("web_library_copies", d.items?.length ?? 0, "{n} copy", "{n} copies");
        }
        return t("web_library_keep_sub", "keep {name}, the other to the trash", {
          name: name(d.items?.[kept]?.[0] ?? ""),
        });
      }
      case "formats":
        return (d.formats ?? []).join(" · ");
      case "name_format":
        return finding.target
          ? t("web_was", "was {name}", { name: name(finding.files[0]?.path ?? finding.title) })
          : t("web_library_no_name", "no name to propose");
      case "wrong_season_folder":
        return t("web_library_season_sub", "in {from}, goes to {to}", {
          from: seasonWord(d.folder_season ?? 0),
          to: seasonWord(d.season ?? 0),
        });
      case "missing_episodes": {
        const missing = (d.missing ?? []) as MissingEpisode[];
        const seasons = [...new Set(missing.map((m) => m.season))];
        return `${seasons.map(seasonWord).join(", ")} · ${tn(
          "web_library_episodes_missing",
          missing.length,
          "{n} episode missing",
          "{n} episodes missing",
        )}`;
      }
      case "missing_tracks":
        return tn(
          "web_library_tracks_missing",
          d.missing?.length ?? 0,
          "{n} track missing",
          "{n} tracks missing",
        );
      case "missing_volumes":
        return tn(
          "web_library_volumes_missing",
          d.missing?.length ?? 0,
          "{n} volume missing",
          "{n} volumes missing",
        );
      case "unidentified":
        return reasonText(finding);
      case "not_compared":
        return t("web_library_not_compared_sub", "numbered otherwise: not compared");
      case "suspect_flac": {
        const count = tn(
          "web_library_suspect_sub",
          suspectTracks(finding).length,
          "{n} track of {total} suspect",
          "{n} tracks of {total} suspect",
        ).replace("{total}", new Intl.NumberFormat(i18n.language).format(d.tracks ?? 0));
        const clue = clueText(d as FlacClue);
        return clue ? `${count} · ${clue}` : count;
      }
      default:
        return finding.folder ?? "";
    }
  }

  function reasonText(finding: Finding): string {
    const n = finding.details.candidates?.length ?? 0;
    switch (finding.details.reason) {
      case "several":
        return tn(
          "web_library_reason_several",
          n,
          "{n} series of this name",
          "{n} series of this name",
        );
      case "editions":
        return tn(
          "web_library_reason_editions",
          n,
          "{n} edition that differs",
          "{n} editions that differ",
        );
      case "other_tracks":
        return t("web_library_reason_other_tracks", "a track is not on the album found");
      default:
        return finding.media_type === "music"
          ? t("web_library_reason_unknown_album", "album not found")
          : t("web_library_reason_unknown_series", "series not found");
    }
  }

  function noneText(finding: Finding): string {
    return finding.media_type === "music"
      ? t("web_library_none_album", "None of these editions")
      : t("web_library_none_series", "None of these series");
  }

  // ------------------------------------------------------- The heading

  const fileCount = $derived(
    report
      ? (report.counts.movies ?? 0) +
          (report.counts.episodes ?? 0) +
          (report.counts.tracks ?? 0) +
          (report.counts.books ?? 0) +
          (report.counts.games ?? 0)
      : 0,
  );

  const rootsText = $derived.by(() => {
    const roots = (report?.roots ?? []).filter((root) => root.available);
    return roots.length === 1
      ? roots[0].path
      : tn("web_library_n_folders", roots.length, "{n} folder", "{n} folders");
  });

  /** "6 ready to fix, 2 to pick, 1 to identify and 3 for info." */
  const leadCounts = $derived.by(() => {
    const parts = [
      [count("ready"), tn("web_library_n_ready", count("ready"), "{n} ready", "{n} ready")],
      [count("pick"), tn("web_library_n_pick", count("pick"), "{n} to pick", "{n} to pick")],
      [
        count("ident"),
        tn("web_library_n_ident", count("ident"), "{n} to identify", "{n} to identify"),
      ],
      [count("info"), tn("web_library_n_info", count("info"), "{n} for info", "{n} for info")],
    ].filter(([n]) => n) as [number, string][];
    if (!parts.length) return "";
    const words = parts.map(([, text]) => text);
    const last = words.pop()!;
    return words.length
      ? t("web_library_and", "{list} and {last}", { list: words.join(", "), last })
      : last;
  });

  /** Why the check is partial: a folder unplugged or unreadable, a service
   * that stopped. */
  const warnings = $derived.by(() => {
    const list: string[] = [];
    for (const root of report?.roots ?? []) {
      if (!root.available) {
        list.push(
          t("web_library_root_gone", "The folder {path} is not there: its media are not checked.", {
            path: root.path,
          }),
        );
      } else if (root.unreadable.length) {
        list.push(
          tn(
            "web_library_unreadable",
            root.unreadable.length,
            "The server cannot read {n} folder of {path}.",
            "The server cannot read {n} folders of {path}.",
            { path: root.path },
          ),
        );
      }
    }
    for (const [mediaType, state] of Object.entries(report?.online ?? {})) {
      const type = TYPE_NAMES[mediaType] ?? mediaType;
      if (state === "quota") {
        list.push(
          t(
            "web_library_online_quota",
            "{type}: the service reached its quota for the day. The next check goes on.",
            { type },
          ),
        );
      } else if (state === "offline") {
        list.push(t("web_library_online_offline", "{type}: the service did not answer.", { type }));
      } else if (state === "no_key") {
        list.push(
          t(
            "web_library_online_no_key",
            "{type}: what is missing is not looked up without a key (Settings).",
            { type },
          ),
        );
      } else if (state === "error") {
        list.push(t("web_library_online_error", "{type}: the service gave an error.", { type }));
      }
    }
    return list;
  });

  // ---------------------------------------------------------- The scene

  const sceneFacts = $derived.by<Fact[]>(() => {
    const list: Fact[] = countFacts(report?.counts ?? {});
    if (summary?.next) {
      list.push({
        label: t("web_library_next", "Next check"),
        value: nextText(summary.next),
      });
    }
    return list;
  });

  /** What a fix did: "1 renamed, 1 moved, 3 to the trash, 1 folder removed". */
  const doneParts = $derived.by(() => {
    if (!done) return [] as [string, number][];
    const fixed = done.findings.filter((f) => done!.result.fixed.includes(f.id));
    const n = (kinds: string[]) => fixed.filter((f) => kinds.includes(f.kind)).length;
    return (
      [
        [
          tn("web_library_done_renamed", n(["name_format"]), "{n} renamed", "{n} renamed"),
          n(["name_format"]),
        ],
        [
          tn("web_library_done_moved", n(["wrong_season_folder"]), "{n} moved", "{n} moved"),
          n(["wrong_season_folder"]),
        ],
        [
          tn(
            "web_library_done_trash",
            n(["duplicate", "no_media_folder"]),
            "{n} to the trash",
            "{n} to the trash",
          ),
          n(["duplicate", "no_media_folder"]),
        ],
        [
          tn(
            "web_library_done_removed",
            n(["empty_folder"]),
            "{n} folder removed",
            "{n} folders removed",
          ),
          n(["empty_folder"]),
        ],
      ] as [string, number][]
    ).filter(([, k]) => k);
  });

  function leftReason(reason: string): string {
    switch (reason) {
      case "changed":
        return t("web_library_left_changed", "changed since the check");
      case "occupied":
        return t("web_library_left_occupied", "another file has this name");
      case "not_empty":
        return t("web_library_left_not_empty", "the folder is no longer empty");
      default:
        return t("web_library_left_failed", "could not be moved");
    }
  }

  const fanPosters = $derived(
    findings
      .map((f) => f.details.poster)
      .filter((p): p is string => !!p)
      .filter((p, i, all) => all.indexOf(p) === i)
      .slice(0, 3),
  );

  /** The size of a path of the report, if the check saw it. */
  function sizeOf(finding: Finding, path: string): string {
    const file = finding.files.find((f) => f.path === path);
    return file ? sizeText(file.size, i18n.language) : "";
  }

  function extensionOf(path: string): string {
    return (path.match(/\.([A-Za-z0-9]{2,4})$/)?.[1] ?? "").toUpperCase();
  }

  const isFolderKind = (finding: Finding) =>
    finding.kind === "empty_folder" || finding.kind === "no_media_folder";
</script>

<!-- The poster of a point, or the drawing of its folder or file. -->
{#snippet thumb(finding: Finding)}
  {@const url = posterUrl(finding.details.poster ?? null)}
  {@const square = finding.media_type === "music"}
  {#if url}
    <span
      class={[
        "block shrink-0 rounded bg-cover bg-center shadow-[inset_0_0_0_1px_rgb(255_255_255/0.1)]",
        square ? "size-11" : "h-[54px] w-9",
      ]}
      style:background-image={`url("${url}")`}
    ></span>
  {:else}
    <span
      class="flex size-11 shrink-0 items-center justify-center rounded-lg bg-surface text-faint shadow-[inset_0_1px_0_var(--color-hi),0_0_0_1px_var(--color-line)]"
    >
      {#if !finding.files.length || isFolderKind(finding)}
        <svg
          width="16"
          height="16"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="1.5"
          stroke-linejoin="round"
          aria-hidden="true"
        >
          <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z" />
        </svg>
      {:else}
        <svg
          width="16"
          height="16"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="1.5"
          stroke-linejoin="round"
          aria-hidden="true"
        >
          <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8Z" /><path
            d="M14 3v5h5"
          />
        </svg>
      {/if}
    </span>
  {/if}
{/snippet}

<!-- The big visual of the scene: the poster on its floor, or a folder. -->
{#snippet visual(finding: Finding)}
  {@const url = bigPosterUrl(finding.details.poster ?? null)}
  {#if url}
    <div
      class={[
        "shrink-0 rounded-xl bg-raised bg-cover bg-center shadow-[0_30px_60px_var(--drop),inset_0_1px_0_rgb(255_255_255/0.25)]",
        finding.media_type === "music" ? "size-[200px]" : "h-[225px] w-[150px]",
      ]}
      style:background-image={`url("${url}")`}
    ></div>
  {:else}
    <div
      class="relative mt-6 flex h-[130px] w-[190px] shrink-0 items-end justify-center rounded-[14px] bg-linear-180 from-key to-surface px-3 pb-3 shadow-[inset_0_1px_0_var(--color-hi),0_0_0_1px_var(--color-line),0_30px_60px_var(--drop)]"
    >
      <span
        class="absolute -top-3 left-4 h-4 w-16 rounded-t-lg bg-key shadow-[inset_0_1px_0_var(--color-hi),0_0_0_1px_var(--color-line)]"
      ></span>
      <span class="truncate font-mono text-[12px] text-muted">
        {name(finding.folder ?? finding.files[0]?.path ?? finding.title)}
      </span>
    </div>
  {/if}
  <div
    class="-mt-1 h-5 w-[210px] shrink-0 rounded-[50%] bg-[radial-gradient(closest-side,var(--drop),transparent)]"
  ></div>
{/snippet}

{#snippet beforeAfter(label: string, to: string, from: string)}
  <div class="mt-5 grid w-full gap-3">
    <div>
      <p class="label mb-1">{label}</p>
      <p class="font-mono text-[12.5px] leading-[1.45] [overflow-wrap:anywhere] text-ink">
        {parent(to)}/<b class="font-semibold text-accent-text">{name(to)}</b>
      </p>
    </div>
    <div>
      <p class="label mb-1">{t("web_library_was", "Was")}</p>
      <p class="font-mono text-[12.5px] leading-[1.45] [overflow-wrap:anywhere] text-faint">
        {from}
      </p>
    </div>
  </div>
{/snippet}

{#snippet missingList(rows: [string, string, string][])}
  <div class="mt-5 w-full">
    <p class="label mb-1.5">{t("web_library_missing", "Missing")}</p>
    <div class="grid">
      {#each rows as [code, title, extra], i (i)}
        <div
          class="grid grid-cols-[64px_minmax(0,1fr)_auto] gap-3 border-t border-line py-[7px] text-[13px] first:border-0"
        >
          <span class="font-mono text-accent-text">{code}</span>
          <span class="truncate">{title}</span>
          <span class="font-mono text-faint">{extra}</span>
        </div>
      {/each}
    </div>
  </div>
{/snippet}

{#snippet dots(label: string, total: number, missing: number[])}
  <div class="grid grid-cols-[76px_minmax(0,1fr)] items-center gap-3 text-[12.5px] text-muted">
    <span>{label}</span>
    <span class="flex flex-wrap gap-[3px]">
      {#each Array.from({ length: total }, (_, i) => i + 1) as n (n)}
        <i
          class={[
            "block h-2.5 w-2.5 rounded-[3px]",
            missing.includes(n) ? "shadow-[inset_0_0_0_1px_var(--color-line-strong)]" : "bg-muted",
          ]}
        ></i>
      {/each}
    </span>
  </div>
{/snippet}

{#snippet actions(finding: Finding)}
  <div class="mt-6 flex justify-center gap-2.5">
    {#if finding.left}
      <button type="button" class="key key-sm" onclick={() => leave(finding, false)}>
        {t("web_library_show_again", "Show again")}
      </button>
    {:else}
      <button type="button" class="key key-sm" onclick={() => leave(finding)}>
        {t("web_library_leave", "Leave as is")}
      </button>
    {/if}
  </div>
{/snippet}

{#snippet say(text: string, tone: "muted" | "caution" = "muted")}
  <p
    class={[
      "mt-5 w-full text-[14px] leading-[1.5]",
      tone === "caution" ? "text-caution" : "text-muted",
    ]}
  >
    {text}
  </p>
{/snippet}

{#snippet findingScene(f: Finding)}
  {@render visual(f)}
  <p class="mt-4 text-center text-[30px] leading-[1.1] font-[650] tracking-[-0.035em]">
    {rowTitle(f)}
  </p>
  <p class="mt-1.5 text-center text-[14px] text-muted">{TYPE_NAMES[f.media_type]}</p>

  {#if f.kind === "duplicate"}
    {@const kept = keptOf(f)}
    <div class="mt-5 w-full">
      <p class="label mb-1">{t("web_library_keep", "Keep")}</p>
      {#each f.details.items ?? [] as copy, i (i)}
        <button
          type="button"
          class={[
            "-mx-3 grid w-[calc(100%+1.5rem)] cursor-pointer grid-cols-[18px_minmax(0,1fr)] gap-3 rounded-[10px] px-3 py-[11px] text-left",
            kept === i ? "bg-raised shadow-[inset_0_1px_0_var(--color-hi)]" : "hover:bg-raised/60",
          ]}
          aria-pressed={kept === i}
          onclick={() => (keep = { ...keep, [f.id]: i })}
        >
          <span
            class={[
              "relative mt-0.5 size-4 rounded-full",
              kept === i
                ? "bg-accent after:absolute after:top-[5px] after:left-[5px] after:size-1.5 after:rounded-full after:bg-on-accent"
                : "shadow-[inset_0_0_0_1.5px_var(--color-line-strong)]",
            ]}
          ></span>
          <span class="min-w-0">
            <span class="block font-mono text-[12.5px] leading-[1.4] [overflow-wrap:anywhere]">
              {copy[0]}
            </span>
            <span class="mt-1 flex flex-wrap gap-2.5 text-[12.5px] text-muted">
              <span class="tag">{extensionOf(copy[0])}</span>
              <span>{sizeOf(f, copy[0])}</span>
              {#if suspectCopies(f)[copy[0]]}
                <span class="text-caution">
                  {t("web_library_suspect_copy", "suspect: {clue}", {
                    clue: clueText(suspectCopies(f)[copy[0]]),
                  })}
                </span>
              {/if}
              {#if kept === i}
                <span class="text-ink">
                  {i === f.details.keep
                    ? t("web_library_kept_best", "kept, best quality")
                    : t("web_library_kept", "kept")}
                </span>
              {:else if kept !== null}
                <span class="text-faint">{t("web_library_to_trash", "to the trash")}</span>
              {/if}
            </span>
          </span>
        </button>
      {/each}
    </div>
    {@render say(
      kept === null && Object.keys(suspectCopies(f)).length
        ? t(
            "web_library_dup_suspect",
            "S.O.K usually keeps the FLAC. This one is suspect: you pick. The other copy goes to the S.O.K trash, on the same disk.",
          )
        : kept === null
          ? t(
              "web_library_dup_pick",
              "Pick the copy to keep. The other goes to the S.O.K trash, on the same disk.",
            )
          : t(
              "web_library_dup_say",
              "The other copy goes to the S.O.K trash, on the same disk. It is emptied after {days} days: until then, the History puts it back.",
              { days: Number(settings.data?.settings.library_trash_days ?? 30) },
            ),
    )}
    {#if f.details.same_data}
      {@render say(
        t(
          "web_library_same_data",
          "These copies are hard links of one file: the one in the trash frees no room while the other stays.",
        ),
        "caution",
      )}
    {/if}
  {:else if f.kind === "formats"}
    <div class="mt-5 grid w-full gap-1">
      {#each f.files as file (file.path)}
        <p class="font-mono text-[12.5px] [overflow-wrap:anywhere]">
          {file.path} <span class="text-faint">· {sizeText(file.size, i18n.language)}</span>
        </p>
      {/each}
    </div>
    {@render say(
      t(
        "web_library_formats_say",
        "Each format stays: a reader takes the EPUB, the PDF keeps the layout. Nothing to fix.",
      ),
    )}
  {:else if f.kind === "name_format"}
    {#if f.target}
      {@render beforeAfter(t("web_library_new_name", "New name"), f.target, f.files[0]?.path ?? "")}
    {:else}
      {@render say(
        t(
          "web_library_no_name_say",
          "This name does not follow your format, and S.O.K cannot tell which name to give: rename it yourself, or leave it as is.",
        ),
      )}
    {/if}
    <div class="mt-5 w-full">
      <Facts
        facts={[
          { label: t("web_library_format", "Format"), value: f.details.format ?? "" },
          {
            label: t("web_library_size", "Size"),
            value: sizeText(f.files[0]?.size ?? 0, i18n.language),
          },
        ]}
      />
    </div>
  {:else if f.kind === "wrong_season_folder" && f.target}
    {@render beforeAfter(t("web_library_goes_to", "Goes to"), f.target, f.files[0]?.path ?? "")}
  {:else if f.kind === "missing_episodes"}
    {@const missing = (f.details.missing ?? []) as MissingEpisode[]}
    <div class="mt-5 grid w-full gap-2">
      {#each f.details.seasons ?? [] as season (season.season)}
        {@render dots(
          seasonWord(season.season),
          season.aired,
          missing.filter((m) => m.season === season.season).map((m) => m.episode),
        )}
      {/each}
    </div>
    {@render missingList(
      missing.map((m) => [
        `S${String(m.season).padStart(2, "0")}E${String(m.episode).padStart(2, "0")}`,
        m.title,
        m.air_date ? day(m.air_date) : "",
      ]),
    )}
    {@render say(
      t(
        "web_library_episodes_say",
        "Only the episodes already aired count, in the seasons you have, without the specials. S.O.K downloads nothing: the list is a reminder.",
      ),
    )}
  {:else if f.kind === "missing_tracks"}
    {@const missing = (f.details.missing ?? []) as MissingTrack[]}
    {@render missingList(missing.map((m) => [String(m.number).padStart(2, "0"), m.title, ""]))}
    {@render say(
      t(
        "web_library_tracks_say",
        "The album is known for sure ({source}): with editions that differ, S.O.K says nothing.",
        { source: f.details.source === "musicbrainz" ? "MusicBrainz" : "Deezer" },
      ),
    )}
  {:else if f.kind === "suspect_flac"}
    {@const tracks = suspectTracks(f)}
    {@const rest = (f.details.tracks ?? 0) - tracks.length}
    <div class="mt-5 grid w-full">
      {#each tracks as track (track.path)}
        <div
          class="grid grid-cols-[40px_minmax(0,1fr)_auto] gap-3 border-t border-line py-[7px] text-[13px] first:border-0"
        >
          <span class="font-mono text-faint">{trackCode(track.path)}</span>
          <span class="truncate" title={track.path}>{trackTitle(track.path)}</span>
          <span class="text-caution">{clueText(track)}</span>
        </div>
      {/each}
      {#if rest > 0}
        <div class="border-t border-line py-[7px] text-[13px] text-faint">
          {tn(
            "web_library_suspect_rest",
            rest,
            "{n} other track, nothing suspect",
            "{n} other tracks, nothing suspect",
          )}
        </div>
      {/if}
    </div>
    <p class="mt-3 w-full font-mono text-[12.5px] [overflow-wrap:anywhere] text-faint">
      {f.folder ?? ""}
    </p>
    {@render say(
      t(
        "web_library_suspect_say",
        "These tracks were likely made from a compressed file (MP3, AAC…). Nothing moves: it is for info.",
      ),
    )}
  {:else if f.kind === "missing_volumes"}
    {@render missingList(
      ((f.details.missing ?? []) as number[]).map((n) => [
        `#${n}`,
        t("web_library_volume", "Volume {n}", { n }),
        "",
      ]),
    )}
    {@render say(
      t(
        "web_library_volumes_say",
        "Only the volumes between your first and your last count: S.O.K does not know where a series ends.",
      ),
    )}
  {:else if f.kind === "not_compared"}
    {@render say(
      t(
        "web_library_not_compared_say",
        "TMDB numbers these episodes otherwise (often an anime): S.O.K does not compare them. With a TVDB key, it tries TVDB too.",
      ),
    )}
  {:else if f.kind === "unidentified"}
    <div class="mt-5 w-full">
      <p class="label mb-1">{t("web_library_in_library", "In your library")}</p>
      <p class="font-mono text-[12.5px] [overflow-wrap:anywhere]">{f.folder}</p>
    </div>
    <div class="mt-5 w-full">
      <p class="label mb-1">
        {f.media_type === "music"
          ? t("web_library_which_edition", "Which edition?")
          : t("web_library_which_series", "Which series?")}
      </p>
      {#each f.details.candidates ?? [] as candidate, i (candidate.id)}
        <button
          type="button"
          disabled={busy}
          class="-mx-3 grid w-[calc(100%+1.5rem)] cursor-pointer grid-cols-[18px_30px_minmax(0,1fr)] items-start gap-3 rounded-[10px] px-3 py-2.5 text-left hover:bg-raised/60"
          onclick={() => choose(f, i)}
        >
          <span class="mt-1 size-4 rounded-full shadow-[inset_0_0_0_1.5px_var(--color-line-strong)]"
          ></span>
          {#if posterUrl(candidate.poster ?? null)}
            <span
              class="block h-[45px] w-[30px] rounded-[4px] bg-cover bg-center"
              style:background-image={`url("${posterUrl(candidate.poster ?? null)}")`}
            ></span>
          {:else}
            <!-- No poster: a drawn screen, never an empty frame. -->
            <span
              class="flex h-[45px] w-[30px] items-center justify-center rounded-[4px] bg-surface text-faint shadow-[inset_0_1px_0_var(--color-hi),0_0_0_1px_var(--color-line)]"
            >
              <svg
                width="14"
                height="14"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                stroke-width="1.5"
                stroke-linejoin="round"
                aria-hidden="true"
              >
                <rect x="3" y="5" width="18" height="12" rx="2" /><path d="M8 21h8M12 17v4" />
              </svg>
            </span>
          {/if}
          <span class="min-w-0">
            <span class="block text-[14px]">
              {candidate.name ?? candidate.title}
              {#if candidate.year}<span class="text-muted">({candidate.year})</span>{/if}
            </span>
            <span class="mt-0.5 line-clamp-2 block text-[12.5px] text-muted">
              {#if candidate.tracks}
                {tn("web_library_tracks", candidate.tracks, "{n} track", "{n} tracks")}
                {#if candidate.artist}· {candidate.artist}{/if}
              {:else}
                {candidate.overview ?? ""}
              {/if}
            </span>
          </span>
        </button>
      {/each}
      <button
        type="button"
        disabled={busy}
        class="-mx-3 grid w-[calc(100%+1.5rem)] cursor-pointer grid-cols-[18px_minmax(0,1fr)] items-center gap-3 rounded-[10px] px-3 py-2.5 text-left text-[14px] text-muted hover:bg-raised/60"
        onclick={() => choose(f, null)}
      >
        <span class="size-4 rounded-full shadow-[inset_0_0_0_1.5px_var(--color-line-strong)]"
        ></span>
        {noneText(f)}
      </button>
    </div>
    {@render say(
      f.media_type === "music"
        ? t(
            "web_library_ident_album_say",
            "S.O.K is not sure which edition this is. Pick yours, once: S.O.K keeps it and compares the album at once, without “Fix”.",
          )
        : t(
            "web_library_ident_series_say",
            "S.O.K is not sure which series this is. Pick the right one, once: S.O.K keeps it and compares its episodes at once, without “Fix”.",
          ),
    )}
  {:else if isFolderKind(f)}
    <div class="mt-5 w-full">
      <p class="label mb-1">{t("web_library_folder", "Folder")}</p>
      <p class="font-mono text-[12.5px] [overflow-wrap:anywhere]">{f.folder}</p>
    </div>
    {#if f.files.length}
      <div class="mt-4 grid w-full">
        <p class="label mb-1">{t("web_library_inside", "What it holds")}</p>
        {#each f.files as file (file.path)}
          <div class="flex justify-between border-t border-line py-1.5 text-[13px] first:border-0">
            <span class="truncate font-mono">{name(file.path)}</span>
            <span class="font-mono text-faint">{sizeText(file.size, i18n.language)}</span>
          </div>
        {/each}
      </div>
    {/if}
    {@render say(
      f.kind === "empty_folder"
        ? t(
            "web_library_empty_say",
            "The folder is empty: it is removed, nothing else. If it is no longer empty when you fix, it stays.",
          )
        : t(
            "web_library_no_media_say",
            "No media left, only side files. The whole folder goes to the S.O.K trash, emptied after {days} days.",
            { days: Number(settings.data?.settings.library_trash_days ?? 30) },
          ),
    )}
  {/if}
  {@render actions(f)}
{/snippet}

{#snippet libraryScene()}
  {#if fanPosters.length}
    <div class="relative mt-2 h-[200px] w-[300px] shrink-0" aria-hidden="true">
      {#each fanPosters as poster, i (poster)}
        {@const pos = [
          [-70, 18, -7],
          [70, 18, 7],
          [0, 0, 0],
        ][fanPosters.length === 1 ? 2 : i]}
        <div
          class="absolute top-0 left-1/2 -ml-[60px] h-[180px] w-[120px] rounded-xl bg-raised bg-cover bg-center shadow-[0_30px_60px_var(--drop),inset_0_1px_0_rgb(255_255_255/0.25)]"
          style:background-image={`url("${bigPosterUrl(poster)}")`}
          style:transform="translate({pos[0]}px, {pos[1]}px) rotate({pos[2]}deg)"
          style:z-index={i === 2 || fanPosters.length === 1 ? 3 : 1}
        ></div>
      {/each}
    </div>
    <div
      class="-mt-1 h-5 w-[240px] shrink-0 rounded-[50%] bg-[radial-gradient(closest-side,var(--drop),transparent)]"
    ></div>
  {/if}
  <p class="mt-4 text-center text-[30px] leading-[1.1] font-[650] tracking-[-0.035em]">
    {t("web_library_yours", "Your library")}
  </p>
  <p class="mt-1.5 text-center text-[14px] text-muted">
    {running ? t("web_library_reading", "being read") : files(fileCount)}
  </p>
  <div class="mt-[22px] w-full"><Facts facts={sceneFacts} /></div>
{/snippet}

{#if summary && !report && !running}
  <!-- Never checked: a full screen. -->
  <div
    class="flex h-full flex-col items-center justify-center px-[120px] pb-10 text-center max-[699px]:px-6"
  >
    <h1 class="m-0 text-[52px] leading-[1.04] font-[650] tracking-[-0.04em]">
      {t("web_library_never_1", "Not checked")}<span class="text-muted">
        {t("web_library_never_2", " yet.")}
      </span>
    </h1>
    <p class="mt-3 max-w-[640px] text-[16px] leading-[1.45] text-muted">
      {t(
        "web_library_never_text",
        "S.O.K reads your destination folders and says what to look at: duplicates, names to fix, episodes and tracks missing, empty folders. Nothing moves before you fix.",
      )}
    </p>
    {#if error}<p class="mt-3 text-[14px] text-danger" role="alert">{error}</p>{/if}
    <div class="mt-[26px]">
      <button type="button" class="key key-primary" onclick={check}>
        {t("web_library_check_now", "Check now")}
      </button>
    </div>
  </div>
{:else}
  <Split open={sceneOpen} onclose={() => (sceneOpen = false)}>
    {#if running}
      <div class="mb-2 text-[11px] leading-4 font-semibold tracking-[0.08em] text-faint uppercase">
        {t("web_library_running_since", "Check in progress · started at {time}", {
          time: time(running.started),
        })}
      </div>
      <h1 class="m-0 text-[50px] leading-[1.04] font-[650] tracking-[-0.04em]">
        {t("web_library_running_1", "Reading")}
        <span class="text-muted">{t("web_library_running_2", "the library.")}</span>
      </h1>
      <p class="mt-3 text-[15px] leading-[1.45] text-muted">
        {flacStep
          ? t(
              "web_library_running_text_flac",
              "No file is changed. S.O.K reads the names and sizes, then the sound of the FLAC (long the first time), then the services say what the series and albums lack.",
            )
          : t(
              "web_library_running_text",
              "Names and sizes only: no file is opened or changed. Then the services say what the series and albums lack.",
            )}
      </p>
      <div
        class="mt-4 h-[3px] w-[420px] max-w-full overflow-hidden rounded-sm bg-line-strong"
        role="progressbar"
        aria-label={t("web_library_running_1", "Reading")}
      >
        <div
          class={[
            "h-full rounded-sm bg-accent transition-[width]",
            !(measured(running.phase) && running.total) && "w-1/3 animate-pulse",
          ]}
          style:width={measured(running.phase) && running.total
            ? `${(100 * running.done) / running.total}%`
            : undefined}
        ></div>
      </div>
      <p class="mt-2 truncate font-mono text-[12.5px] text-faint">
        {#if running.phase === "purge"}
          {t("web_library_phase_purge", "Emptying the old days of the trash")}
        {:else if running.phase === "read"}
          {running.folder ?? ""} · {tn(
            "web_library_folders_read",
            running.folders,
            "{n} folder read",
            "{n} folders read",
          )}
        {:else if running.phase === "flac"}
          {t("web_library_phase_flac", "Sound of the FLAC · {done} / {total}", {
            done: running.done,
            total: running.total,
          })}
        {:else}
          {TYPE_NAMES[running.media_type ?? ""] ?? ""} · {running.done} / {running.total}
        {/if}
      </p>
      <div class="mt-7 grid max-w-[520px]">
        {#each steps as [phase, label], i (phase)}
          {@const now = steps.findIndex(([step]) => step === running.phase)}
          <div
            class="grid grid-cols-[1fr_auto] border-t border-line py-2.5 text-[14px] first:border-0"
          >
            <span class={i <= now ? "text-ink" : "text-faint"}>{label}</span>
            <span
              class={["font-mono text-[12.5px]", i === now ? "text-accent-text" : "text-faint"]}
            >
              {i < now
                ? t("web_library_step_done", "done")
                : i === now
                  ? t("web_library_step_now", "in progress")
                  : t("web_library_step_wait", "to come")}
            </span>
          </div>
        {/each}
      </div>
      <div class="flex-1"></div>
      <div class="dock flex items-center gap-2.5 pt-4">
        <button type="button" class="key" onclick={stop}>{t("web_library_stop", "Stop")}</button>
      </div>
    {:else if report}
      <div class="mb-2 text-[11px] leading-4 font-semibold tracking-[0.08em] text-faint uppercase">
        {#if done}
          {t("web_library_fixed_at", "Fixed at {time}", { time: time(done.at) })}
        {:else}
          {#if !report.complete}{t("web_library_partial", "Partial check")} ·{/if}
          {t("web_library_checked", "Checked {when}", { when: checkedWhen(summary!.last!.date) })}
        {/if}
      </div>
      <h1 class="m-0 text-[50px] leading-[1.04] font-[650] tracking-[-0.04em]">
        {#if done}
          {tn("web_library_n_fixed", done.result.fixed.length, "{n} point", "{n} points")}
          <span class="text-muted">{t("web_library_fixed_word", "fixed.")}</span>
        {:else if shown.length}
          {tn("web_library_n_points", shown.length, "{n} point", "{n} points")}
          <span class="text-muted">{t("web_library_to_look_at", "to look at.")}</span>
        {:else}
          {t("web_library_clean_1", "Nothing")}
          <span class="text-muted">{t("web_library_clean_2", "to report.")}</span>
        {/if}
      </h1>
      <p class="mt-3 text-[15px] leading-[1.45] text-muted">
        {#if done}
          {doneParts.map(([text]) => text).join(", ")}.
          <b class="font-medium text-ink">
            {t("web_library_undo_hint", "Everything can be undone")}
          </b>
          {t("web_library_undo_hint_2", "from the History.")}
          {#each Object.entries(done.result.left) as [id, reason] (id)}
            <br /><span class="text-caution">
              {rowTitle(done.findings.find((f) => f.id === id) ?? findings[0])}: {leftReason(
                reason,
              )}.
            </span>
          {/each}
        {:else}
          {t("web_library_lead_in", "In {roots}, {files}.", {
            roots: rootsText,
            files: files(fileCount),
          })}
          {#if shown.length}
            {leadCounts}.
          {:else}
            {t(
              "web_library_clean_text",
              "No duplicate, no name to fix, no episode or track missing.",
            )}
            {#if summary?.next}
              {t("web_library_next_text", "Next check {when}.", { when: nextText(summary.next) })}
            {/if}
          {/if}
        {/if}
      </p>
      {#if warnings.length && !done}
        <div class="mt-3 grid gap-1 text-[14px] text-caution" role="status">
          {#each warnings as warning, i (i)}<p>{warning}</p>{/each}
        </div>
      {/if}
      {#if error}<p class="mt-3 text-[14px] text-danger" role="alert">{error}</p>{/if}

      {#if findings.length}
        <div
          class="mt-[22px] mb-2.5 flex flex-wrap items-baseline gap-x-5 gap-y-1 text-[14px] font-semibold text-faint"
        >
          {#if done}
            <span class="text-ink">
              {t("web_library_still", "Still to look at")}<small
                class="ml-1 font-mono text-[11.5px] font-medium"
              >
                {visible.length}
              </small>
            </span>
          {:else}
            {#each [["all", t("web_library_filter_all", "All"), shown.length], ["ready", t("web_library_filter_ready", "Ready"), count("ready")], ["pick", t("web_library_filter_pick", "To pick"), count("pick")], ["ident", t("web_library_filter_ident", "To identify"), count("ident")], ["info", t("web_library_filter_info", "For info"), count("info")], ["left", t("web_library_filter_left", "Left"), count("left")]] as [key, label, n] (key)}
              {#if key === "all" || n || filter === key}
                <button
                  type="button"
                  class={["cursor-pointer", filter === key ? "text-ink" : "hover:text-muted"]}
                  aria-pressed={filter === key}
                  onclick={() => {
                    filter = key as Filter;
                    openId = null;
                  }}
                >
                  {label}<small class="ml-1 font-mono text-[11.5px] font-medium">{n}</small>
                </button>
              {/if}
            {/each}
          {/if}
        </div>
      {/if}

      <div class="-mx-2.5">
        {#each visible as finding, i (finding.id)}
          {#if i === 0 || visible[i - 1].media_type !== finding.media_type}
            <p class="label mt-[18px] mb-1.5 px-3.5 first:mt-1">
              {TYPE_NAMES[finding.media_type]}
              <small class="ml-1 font-mono">
                {visible.filter((f) => f.media_type === finding.media_type).length}
              </small>
            </p>
          {/if}
          {@const status = statusOf(finding)}
          <div
            role="button"
            tabindex="0"
            aria-current={finding.id === open?.id ? "true" : undefined}
            class={[
              "grid cursor-pointer grid-cols-[44px_minmax(0,1fr)_auto] items-center gap-x-4 rounded-xl px-3.5 py-[9px]",
              finding.id === open?.id
                ? "bg-raised shadow-[inset_0_1px_0_var(--color-hi)]"
                : "hover:bg-raised/60",
              status === "left" && "opacity-55",
            ]}
            onclick={() => openFinding(finding)}
            onkeydown={(event) => event.key === "Enter" && openFinding(finding)}
          >
            <span class="flex justify-center">{@render thumb(finding)}</span>
            <span class="min-w-0">
              <span
                class="block truncate text-[16px] leading-[22px] font-semibold tracking-[-0.02em]"
              >
                {rowTitle(finding)}
              </span>
              <span
                class={[
                  "block truncate text-[13px] text-muted",
                  (isFolderKind(finding) || finding.kind === "name_format") &&
                    "font-mono text-[12.5px]",
                ]}
              >
                {rowSub(finding)}
              </span>
            </span>
            <span
              class={[
                "text-[12.5px] whitespace-nowrap",
                status === "pick" || status === "ident" ? "text-accent-text" : "text-faint",
              ]}
            >
              {actText(finding)}
            </span>
          </div>
        {/each}
      </div>

      <div class="flex-1"></div>
      <div class="dock flex flex-wrap items-center gap-2.5 pt-4">
        {#if done}
          <a href={href("/history")} onclick={follow} class="key">
            {t("web_library_see_history", "See the history")}
          </a>
          <button type="button" class="key" onclick={check}>
            {t("web_library_check_again", "Check again")}
          </button>
        {:else}
          {#if shown.length}
            <button
              type="button"
              class="key key-primary"
              disabled={!ready.length || busy}
              onclick={fix}
            >
              {t("web_library_fix", "Fix")}<span class="legend">{ready.length}</span>
            </button>
          {/if}
          <button type="button" class="key" onclick={check}>
            {t("web_library_check_again", "Check again")}
          </button>
          {#if shown.length}
            <p class="text-[13px] text-faint">
              {t(
                "web_library_fix_note",
                "Nothing moves before “Fix”. Each fix goes to the History and can be undone.",
              )}
            </p>
          {/if}
        {/if}
      </div>
    {/if}

    {#snippet scene()}
      {#if open && !running}
        {@render findingScene(open)}
      {:else}
        {@render libraryScene()}
      {/if}
    {/snippet}
  </Split>
{/if}
