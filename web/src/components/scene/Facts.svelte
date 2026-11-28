<script lang="ts">
  // A sheet of facts joined by a dotted line, as on the scene of the desktop
  // app: "Taille ........ 18,4 Go". A tone colors the value. A long label (a
  // path) goes on several lines; the dots and the value follow its last one.
  // A fact with onclick opens something: its label is underlined with dots
  // and its value ends with "›".
  export interface Fact {
    label: string;
    value: string;
    tone?: "caution" | "faint";
    onclick?: () => void;
  }

  let { facts }: { facts: Fact[] } = $props();
</script>

<dl class="grid w-full gap-[9px]">
  {#each facts as fact, i (i)}
    <div class="flex [align-items:last_baseline] gap-2 text-[14px] text-muted">
      <dt class="min-w-0 [overflow-wrap:anywhere]">
        {#if fact.onclick}
          <button
            type="button"
            class="cursor-pointer text-left text-ink underline decoration-line-strong decoration-dotted underline-offset-4 hover:decoration-accent"
            onclick={fact.onclick}>{fact.label}</button
          >
        {:else}
          {fact.label}
        {/if}
      </dt>
      <span class="min-w-4 flex-1 -translate-y-1 border-b border-dotted border-line-strong"></span>
      <dd
        class={[
          "shrink-0 font-mono text-[13px]",
          fact.tone === "caution"
            ? "text-caution"
            : fact.tone === "faint"
              ? "text-faint"
              : "text-ink",
        ]}
      >
        {fact.value}{#if fact.onclick}<span class="ml-1.5 text-faint" aria-hidden="true">›</span
          >{/if}
      </dd>
    </div>
  {/each}
</dl>
