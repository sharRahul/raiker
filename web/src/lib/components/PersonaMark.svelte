<!-- A persona's initial in its colour, to tell personas apart at a glance. -->
<script lang="ts">
  let { name, color = "slate" }: { name: string; color?: string } = $props();
</script>

<span class="mark" data-color={color} aria-hidden="true">{name.slice(0, 1).toUpperCase()}</span>

<style>
  .mark { display: inline-grid; place-items: center; width: 1.6rem; height: 1.6rem; flex: none; border-radius: 50%; font-size: var(--text-xs); font-weight: 500; color: var(--persona-text); background: var(--persona-slate); }
  .mark[data-color="blue"] { background: var(--persona-blue); }
  .mark[data-color="green"] { background: var(--persona-green); }
  .mark[data-color="amber"] { background: var(--persona-amber); }
  .mark[data-color="rose"] { background: var(--persona-rose); }
  .mark[data-color="violet"] { background: var(--persona-violet); }
</style>
