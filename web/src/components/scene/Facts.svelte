<script lang="ts">
  // A sheet of facts joined by a dotted line, as on the scene of the desktop
  // app: "Taille ........ 18,4 Go". A tone colors the value. A long label (a
  // path) goes on several lines within 60% of the width; a long value goes on
  // several lines in what is left. The dots and the value follow the last
  // line of the label.
  // A fact with onclick opens something: its label is underlined with dots
  // and its value ends with "›".
  export interface Fact {
    label: string;
    value: string;
    /** The whole value, under the mouse (a shortened path). */
    title?: string;
    tone?: "caution" | "faint";
    onclick?: () => void;
  }

  let { facts }: { facts: Fact[] } = $props();
</script>

<dl class="grid w-full gap-[9px]">
  {#each facts as fact, i (i)}
    <div class="flex [align-items:last_baseline] gap-2 text-[14px] text-muted">
      <!-- A label keeps its width up to 60%: a short one never breaks; a
           path breaks within it. A value too long goes on several lines. -->
      <dt class="max-w-[60%] shrink-0 [overflow-wrap:anywhere]">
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
        title={fact.title}
        class={[
          "min-w-0 text-right font-mono text-[13px] [overflow-wrap:anywhere]",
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
