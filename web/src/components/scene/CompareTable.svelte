<script lang="ts">
  // The before / after of a movie or an album the library already has, as on
  // the scene of the desktop app: each criterion with the old copy then the
  // new one, the better side in ink, an unknown old quality in the caution
  // color, the size for information, and where each quality was read. A
  // track: its format (the family decides), then its quality.
  import {
    trackFormat,
    isTrack,
    qualityParts,
    winner,
    type Criterion,
    type Quality,
    type Verdict,
  } from "../../lib/copies";
  import { clueText } from "../../lib/flac";
  import { i18n, t } from "../../lib/i18n.svelte";
  import { sizeText } from "../../lib/disks";

  let { verdict }: { verdict: Verdict } = $props();

  const criteria: [Criterion, () => string][] = [
    ["resolution", () => t("copies_resolution", "Resolution")],
    ["image", () => t("copies_image", "Image")],
    ["codec", () => t("copies_codec", "Codec")],
    ["source", () => t("copies_source", "Source")],
  ];

  const old = $derived(qualityParts(verdict.old));
  const now = $derived(qualityParts(verdict.new));
  const track = $derived(isTrack(verdict));
  // A track: the side the family of its format puts first.
  const trackWinner = $derived(
    verdict.reason === "format" ? (verdict.verdict === "better" ? "new" : "old") : "",
  );

  /** "16 bits · 44.1 kHz" of a lossless track, "320 kbit/s" of a lossy one. */
  function audioQuality(quality: Quality): string {
    if (quality.lossless && quality.bits && quality.sample_rate) {
      const rate = new Intl.NumberFormat(i18n.language).format(quality.sample_rate / 1000);
      return t("copies_bits_rate", "{bits} bits · {rate} kHz", { bits: quality.bits, rate });
    }
    return quality.bitrate ? t("copies_bitrate", "{n} kbit/s", { n: quality.bitrate }) : "";
  }

  /** The "Checked" line of a track: what the fake FLAC check said of the
   * new one; null when it was not read. */
  const checked = $derived.by<string | null>(() => {
    if (!track) return null;
    if (verdict.flac?.status === "ok") return t("copies_flac_ok", "nothing suspect");
    if (verdict.flac?.status === "suspect") return clueText(verdict.flac);
    if (verdict.reason === "checking") return t("copies_flac_checking", "reading…");
    return null;
  });

  function size(bytes: number | null): string {
    return bytes ? sizeText(bytes, i18n.language) : "—";
  }

  function readFrom(where: string): string {
    const names: Record<string, string> = {
      name: t("copies_from_name", "file name"),
      history: t("copies_from_history", "original name"),
      file: t("copies_from_file", "the file"),
    };
    return names[where] ?? "";
  }
</script>

{#snippet line(label: string, before: string, after: string, side: string)}
  <tr>
    <td class="truncate text-[14px] text-muted">{label}</td>
    <td class={["truncate font-mono text-[13px]", side === "old" ? "text-ink" : "text-faint"]}>
      {before || "—"}
    </td>
    <td class={["truncate font-mono text-[13px]", side === "new" ? "text-ink" : "text-faint"]}>
      {after || "—"}
    </td>
  </tr>
{/snippet}

<table class="w-full table-fixed border-collapse text-left">
  <thead>
    <tr
      class="text-[11px] font-semibold tracking-[0.08em] text-faint uppercase [&>th]:pb-2 [&>th]:font-semibold"
    >
      <th class="w-[26%]"></th>
      <th class="truncate">{t("copies_in_library", "In your library")}</th>
      <th class="truncate">{t("copies_arrives", "Arrives")}</th>
    </tr>
  </thead>
  <tbody class="[&_td]:py-[5px] [&>tr]:border-t [&>tr]:border-line">
    {#if track}
      {@render line(
        t("copies_format", "Format"),
        trackFormat(verdict.old),
        trackFormat(verdict.new),
        trackWinner,
      )}
      {@render line(
        t("copies_quality", "Quality"),
        audioQuality(verdict.old),
        audioQuality(verdict.new),
        trackWinner,
      )}
      {#if checked !== null}
        <!-- A lossy track is never read: "—". -->
        <tr>
          <td class="truncate text-[14px] text-muted">{t("copies_flac_checked", "Checked")}</td>
          <td class="truncate font-mono text-[13px] text-faint">—</td>
          <!-- A sentence, not a value: the text font, so that it fits. -->
          <td
            class={[
              "truncate text-[13px]",
              verdict.flac?.status === "suspect"
                ? "text-caution"
                : trackWinner === "new"
                  ? "text-ink"
                  : "text-faint",
            ]}
          >
            {checked}
          </td>
        </tr>
      {/if}
    {/if}
    {#each track ? [] : criteria as [criterion, label] (criterion)}
      {@const side = winner(verdict, criterion)}
      <tr>
        <td class="truncate text-[14px] text-muted">{label()}</td>
        <td
          class={[
            "truncate font-mono text-[13px]",
            !old[criterion] ? "text-caution" : side === "old" ? "text-ink" : "text-faint",
          ]}
        >
          {old[criterion] || t("copies_unknown", "unknown")}
        </td>
        <td class={["truncate font-mono text-[13px]", side === "new" ? "text-ink" : "text-faint"]}>
          {now[criterion] || "—"}
        </td>
      </tr>
    {/each}
    <tr>
      <td class="truncate text-[14px] text-muted">{t("copies_size", "Size")}</td>
      <td class="truncate font-mono text-[13px] text-faint">{size(verdict.old_size)}</td>
      <td class="truncate font-mono text-[13px] text-faint">{size(verdict.new_size)}</td>
    </tr>
    <tr class="text-[12px] text-faint">
      <td class="truncate">{t("copies_read_in", "Read in")}</td>
      <td class="truncate">
        {verdict.old.resolution || verdict.old.format
          ? readFrom(verdict.old.read_from)
          : t("copies_from_nothing", "nothing sure")}
      </td>
      <td class="truncate">{readFrom(verdict.new.read_from)}</td>
    </tr>
  </tbody>
</table>
