<script lang="ts">
  // The tags of an album, as on the scene of the desktop app: each field
  // with what the tracks have and what S.O.K writes. A field written is in
  // ink; one kept repeats the same value, faint, so what is new shows at a
  // glance. The last line counts the tracks completed.
  import { t } from "../../lib/i18n.svelte";
  import { cellText, countText, fieldLabel, type Tags } from "../../lib/tags";

  let { tags }: { tags: Tags } = $props();
</script>

<table class="w-full table-fixed border-collapse text-left">
  <thead>
    <tr
      class="text-[11px] font-semibold tracking-[0.08em] text-faint uppercase [&>th]:pb-2 [&>th]:font-semibold"
    >
      <th class="w-[30%]"></th>
      <th class="truncate pr-3">{t("tags_in_tracks", "In the tracks")}</th>
      <th class="truncate">{t("tags_sok_writes", "S.O.K writes")}</th>
    </tr>
  </thead>
  <tbody class="[&_td]:py-[5px] [&>tr]:border-t [&>tr]:border-line">
    {#each tags.rows as row (row.field)}
      <tr>
        <td class="truncate pr-3 text-[14px] text-muted">{fieldLabel(row.field)}</td>
        <td class="truncate pr-3 font-mono text-[13px] text-faint">
          {cellText(row.was, row.field)}
        </td>
        <td class={["truncate font-mono text-[13px]", row.changed ? "text-ink" : "text-faint"]}>
          {cellText(row.written, row.field)}
        </td>
      </tr>
    {/each}
    <tr>
      <td colspan="2" class="truncate pt-2 text-[14px] text-muted">
        {t("tags_completed", "Tracks completed")}
      </td>
      <td
        class={[
          "pt-2 text-right font-mono text-[13px]",
          tags.completed ? "text-ink" : "text-faint",
        ]}
      >
        {countText(tags.completed, tags.total)}
      </td>
    </tr>
  </tbody>
</table>
