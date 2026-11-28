<script lang="ts">
  // The tracks without a language of the videos of a row, over the scene:
  // what S.O.K does with each and why, and a language to give it by hand.
  // A click on the language opens words: Automatic (back to S.O.K's guess),
  // the likely languages, then "Other language…" for all the others.
  import { channelsText, languageName } from "../../lib/format";
  import { i18n, t, tn } from "../../lib/i18n.svelte";
  import type { RowTrackLanguages, TrackChoice } from "../../lib/rows";

  let {
    title,
    subtitle,
    languages,
    codes,
    pending,
    onchoose,
    onforce,
    onclose,
  }: {
    title: string;
    /** "was Dune.2021.mkv", or the season of a series. */
    subtitle: string;
    languages: RowTrackLanguages;
    /** The languages a track can be given. */
    codes: string[];
    /** Whether the row waits for these languages (unsure_languages). */
    pending: boolean;
    onchoose: (track: TrackChoice, language: string | null) => void;
    /** Let the row go without the languages it waits for (true), or not. */
    onforce: (forced: boolean) => void;
    onclose: () => void;
  } = $props();

  const writable = $derived(languages.blocked === null);
  const keyOf = (track: TrackChoice) => `${track.kind}:${track.position}`;
  let editing = $state<string | null>(null);
  let all = $state(false);

  const name = (code: string) => languageName(code, i18n.language);

  /** The interface language, English and the original language, first. */
  const likely = $derived(
    [i18n.language, "en", languages.original].filter(
      (code, index, list): code is string =>
        Boolean(code) && codes.includes(code as string) && list.indexOf(code) === index,
    ),
  );
  const others = $derived(
    codes
      .filter((code) => !likely.includes(code))
      .sort((a, b) => name(a).localeCompare(name(b), i18n.language)),
  );

  const groups = $derived(
    (
      [
        ["audio", t("web_tracks_audio", "Audio")],
        ["subtitles", t("web_tracks_subtitles", "Subtitles")],
      ] as const
    )
      .map(([kind, label]) => ({
        label,
        tracks: languages.tracks.filter((track) => track.kind === kind),
      }))
      .filter((group) => group.tracks.length),
  );

  function describe(track: TrackChoice): string {
    const codec = [track.codec, channelsText(track.channels)].filter(Boolean).join(" ");
    return [track.name ? `« ${track.name} »` : "", codec].filter(Boolean).join(" · ");
  }

  function why(track: TrackChoice): string {
    switch (track.reason) {
      case "name":
        return t("web_track_why_name", "from its name");
      case "release":
        return t("web_track_why_release", "from the file name");
      case "original":
        return t("web_track_why_original", "the original language");
      case "text":
        return t("web_track_why_text", "its text is read");
      case "multi":
        return t("web_track_why_multi", "MULTI: several languages possible");
      case "several":
        return t("web_track_why_several", "several audio tracks: not sure");
      case "picture":
        return t("web_track_why_picture", "a picture: only its name counts");
      default:
        return t("web_track_why_unknown", "nothing says it");
    }
  }

  /** What the track gets, and the line under it. */
  function shownOf(track: TrackChoice): { value: string; note: string; tone: string } {
    const guess = track.language ? name(track.language) : null;
    if (!writable) {
      return {
        value: t("web_track_none", "no language"),
        note:
          track.reason === "text"
            ? t("web_track_would_read", "its text would have been read")
            : guess
              ? t("web_track_would_put", "S.O.K would have put {language}", { language: guess })
              : why(track),
        tone: "text-muted",
      };
    }
    if (track.choice) {
      return {
        value: name(track.choice),
        note: t("web_track_chosen", "chosen by you"),
        tone: "text-ink",
      };
    }
    if (!languages.auto) {
      return {
        value: t("web_track_to_choose", "to choose"),
        note: guess
          ? t("web_track_suggests", "S.O.K suggests {language}", { language: guess })
          : why(track),
        tone: "text-muted",
      };
    }
    if (track.reason === "text") {
      return {
        value: t("web_track_when_renaming", "when renaming"),
        note: why(track),
        tone: "text-muted",
      };
    }
    if (guess) return { value: guess, note: why(track), tone: "text-ink" };
    return { value: t("web_track_to_choose", "to choose"), note: why(track), tone: "text-caution" };
  }

  function choose(track: TrackChoice, language: string | null) {
    editing = null;
    all = false;
    onchoose(track, language);
  }
</script>

<div class="flex w-full flex-1 flex-col self-stretch">
  <button
    type="button"
    class="cursor-pointer self-start text-[13px] text-muted hover:text-ink"
    onclick={onclose}>← {title}</button
  >
  <p class="mt-[18px] text-[30px] leading-[1.1] font-[650] tracking-[-0.035em]">
    {t("web_track_languages", "Track languages")}
  </p>
  <p class="mt-2 truncate font-mono text-[12.5px] text-faint">{subtitle}</p>
  {#if languages.blocked === "link"}
    <p class="mt-3 text-[13.5px] leading-normal text-caution">
      {t(
        "web_tracks_blocked_link",
        "With hard links, the file is the torrent's: it must not change, no language is written. Choose Copy or Move in Settings.",
      )}
    </p>
  {:else if languages.blocked === "convert"}
    <p class="mt-3 text-[13.5px] leading-normal text-caution">
      {t(
        "web_tracks_blocked_convert",
        "An MP4 gets its languages once converted to MKV. Turn on “Convert videos to MKV” in Settings.",
      )}
    </p>
  {:else}
    <p class="mt-3 text-[13.5px] leading-normal text-muted">
      {languages.auto
        ? t(
            "web_tracks_lead",
            "The tracks without a language. S.O.K fills in those it is sure of; choose for the others, or to correct it.",
          )
        : t(
            "web_tracks_lead_manual",
            "The tracks without a language. “Fill in track languages” is off: S.O.K writes only the languages you choose.",
          )}
      {#if languages.files > 1}
        {tn(
          "web_tracks_for_all",
          languages.files,
          "A choice holds for the {n} file of the row.",
          "A choice holds for the {n} files of the row.",
        )}
      {/if}
    </p>
  {/if}

  {#each groups as group (group.label)}
    <p class="label mt-[26px] mb-2">{group.label}</p>
    {#each group.tracks as track (keyOf(track))}
      {@const shown = shownOf(track)}
      {@const open = editing === keyOf(track)}
      <div
        class={[
          "border-t border-line py-3",
          open &&
            "bg-[linear-gradient(90deg,transparent,var(--color-raised)_12%,var(--color-raised)_88%,transparent)]",
        ]}
      >
        <div class="grid grid-cols-[minmax(0,1fr)_minmax(0,46%)] items-baseline gap-4">
          <div class="min-w-0">
            <p class="text-[14px] font-semibold">
              {t("web_track_n", "Track {n}", { n: track.position })}
            </p>
            {#if describe(track)}
              <p class="mt-[3px] font-mono text-[12px] text-faint">{describe(track)}</p>
            {/if}
            {#if languages.files > 1}
              <p class="mt-[3px] font-mono text-[12px] text-faint">
                {t("web_track_missing_in", "no language in {missing} of {files}", {
                  missing: track.missing,
                  files: languages.files,
                })}
              </p>
            {/if}
          </div>
          <div class="text-right">
            {#if writable}
              <button
                type="button"
                class={[
                  "cursor-pointer font-mono text-[13px] whitespace-nowrap underline decoration-line-strong decoration-dotted underline-offset-4 hover:decoration-accent",
                  shown.tone,
                ]}
                aria-expanded={open}
                onclick={() => {
                  editing = open ? null : keyOf(track);
                  all = false;
                }}>{shown.value}</button
              >
            {:else}
              <p class={["font-mono text-[13px] whitespace-nowrap", shown.tone]}>{shown.value}</p>
            {/if}
            <p
              class={[
                "mt-[3px] text-[12px]",
                track.choice && writable ? "text-accent-text" : "text-faint",
              ]}
            >
              {shown.note}
            </p>
          </div>
        </div>
        {#if open}
          <div class="mt-3 flex flex-wrap gap-x-4 gap-y-2 font-mono text-[13px] text-faint">
            <button
              type="button"
              class={["cursor-pointer hover:text-ink", !track.choice ? "text-ink" : "text-muted"]}
              onclick={() => choose(track, null)}
            >
              {#if !track.choice}<span
                  class="mr-[7px] inline-block size-1.5 -translate-y-px rounded-full bg-accent"
                ></span>{/if}{track.language && languages.auto
                ? t("web_track_auto_is", "Automatic ({language})", {
                    language: name(track.language),
                  })
                : t("web_track_auto", "Automatic")}
            </button>
            {#each likely as code (code)}
              <button
                type="button"
                class={["cursor-pointer hover:text-ink", track.choice === code && "text-ink"]}
                onclick={() => choose(track, code)}
              >
                {#if track.choice === code}<span
                    class="mr-[7px] inline-block size-1.5 -translate-y-px rounded-full bg-accent"
                  ></span>{/if}{name(code)}
              </button>
            {/each}
            <button
              type="button"
              class="cursor-pointer text-accent-text"
              onclick={() => (all = !all)}
            >
              {all
                ? t("web_track_fewer", "Fewer languages")
                : t("web_track_other", "Other language…")}
            </button>
          </div>
          {#if all}
            <div
              class="mt-3 grid grid-cols-2 gap-x-3.5 gap-y-1.5 border-t border-dotted border-line-strong pt-3 font-mono text-[12.5px] text-faint sm:grid-cols-4"
            >
              {#each others as code (code)}
                <button
                  type="button"
                  class={[
                    "cursor-pointer text-left hover:text-ink",
                    track.choice === code && "text-ink",
                  ]}
                  onclick={() => choose(track, code)}>{name(code)}</button
                >
              {/each}
            </div>
          {/if}
        {/if}
      </div>
    {/each}
  {/each}

  <div class="flex-1"></div>
  <div class="flex flex-wrap items-center gap-x-3.5 gap-y-2.5 pt-[22px]">
    <button type="button" class="key key-sm" onclick={onclose}>{t("web_done", "Done")}</button>
    {#if pending}
      <button type="button" class="key key-sm" onclick={() => onforce(true)}>
        {t("web_languages_force", "Put away without these languages")}
      </button>
    {:else if languages.forced}
      <span class="text-[12.5px] text-muted">
        {t("web_languages_forced", "Put away without these languages.")}
        <button
          type="button"
          class="cursor-pointer text-accent-text underline decoration-dotted underline-offset-[3px]"
          onclick={() => onforce(false)}>{t("web_languages_wait_again", "Wait again")}</button
        >
      </span>
    {/if}
    <span class="text-[12.5px] text-faint">
      {t("web_tracks_kept", "Kept while the file does not change.")}
    </span>
  </div>
</div>
