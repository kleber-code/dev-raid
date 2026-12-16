<script>
  // A message as it was meant: tables, code, titles, bold, links and mentions. Everything goes in as text (no HTML).
  import { blocks, spans } from "./markup.js";
  import { parts } from "./mentions.js";
  let { text } = $props();
  const bs = $derived(blocks(text));
</script>

{#snippet words(t)}{#each parts(t) as p}{#if p.url}<a href={p.url} target="_blank" rel="noopener noreferrer">{p.t}</a>{:else if p.all}<mark class="at-all">{p.t}</mark>{:else if p.mention}<mark class="mention">{p.t}</mark>{:else}{p.t}{/if}{/each}{/snippet}
{#snippet line(t)}{#each spans(t) as s}{#if s.code !== undefined}<code>{s.code}</code>{:else if s.b}<strong>{@render words(s.b)}</strong>{:else}{@render words(s.t)}{/if}{/each}{/snippet}

{#each bs as b}{#if b.table}<div class="md-table" role="region" aria-label="table"><table>
      <thead><tr>{#each b.table.head as c, i}<th class="al-{b.table.align[i]}">{@render line(c)}</th>{/each}</tr></thead>
      <tbody>{#each b.table.rows as r}<tr>{#each r as c, i}<td class="al-{b.table.align[i]}">{@render line(c)}</td>{/each}</tr>{/each}</tbody>
    </table></div>{:else if b.code !== undefined}<pre class="lv-code">{b.code}</pre>{:else if b.h}<strong class="md-h">{@render words(b.h)}</strong>{:else}<span class="md-text">{@render line(b.text)}</span>{/if}{/each}
