<script lang="ts">
  // The before / after of a movie the library already has, as on the scene of
  // the desktop app: each criterion with the old copy then the new one, the
  // better side in ink, an unknown old quality in the caution color, the
  // size for information, and where each quality was read.
  import { qualityParts, winner, type Criterion, type Verdict } from "../../lib/copies";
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
    {#each criteria as [criterion, label] (criterion)}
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
        {verdict.old.resolution
          ? readFrom(verdict.old.read_from)
          : t("copies_from_nothing", "nothing sure")}
      </td>
      <td class="truncate">{readFrom(verdict.new.read_from)}</td>
    </tr>
  </tbody>
</table>
