<script lang="ts">
  // What a rename writes into the files, as on the scene of the desktop app:
  // each field with what the files have and what S.O.K writes. A field
  // written is in ink; one kept repeats the same value, faint, so what is
  // new shows at a glance. The last line sums it up: the tracks completed of
  // an album, what happens to the sheet of a book (lib/tags.ts).
  import { t } from "../../lib/i18n.svelte";
  import { cellText, type Table } from "../../lib/tags";

  let { table }: { table: Table } = $props();
  const [footLabel, footValue, footWritten] = $derived(table.foot);
</script>

<table class="w-full table-fixed border-collapse text-left">
  <thead>
    <tr
      class="text-[11px] font-semibold tracking-[0.08em] text-faint uppercase [&>th]:pb-2 [&>th]:font-semibold"
    >
      <th class="w-[30%]"></th>
      <th class="truncate pr-3">{table.head}</th>
      <th class="truncate">{t("tags_sok_writes", "S.O.K writes")}</th>
    </tr>
  </thead>
  <tbody class="[&_td]:py-[5px] [&>tr]:border-t [&>tr]:border-line">
    {#each table.rows as row (row.field)}
      <tr>
        <td class="truncate pr-3 text-[14px] text-muted">{table.label(row.field)}</td>
        <td
          class="truncate pr-3 font-mono text-[13px] text-faint"
          title={cellText(row.was, row.field)}
        >
          {cellText(row.was, row.field)}
        </td>
        <td
          class={["truncate font-mono text-[13px]", row.changed ? "text-ink" : "text-faint"]}
          title={cellText(row.written, row.field)}
        >
          {cellText(row.written, row.field)}
        </td>
      </tr>
    {/each}
    <tr>
      <td class="truncate pt-2 text-[14px] text-muted">{footLabel}</td>
      <td
        colspan="2"
        class={[
          "truncate pt-2 text-right font-mono text-[13px]",
          footWritten ? "text-ink" : "text-faint",
        ]}
      >
        {footValue}
      </td>
    </tr>
  </tbody>
</table>
