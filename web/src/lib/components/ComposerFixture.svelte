<script lang="ts">
  import Composer from "./Composer.svelte";
  let { dropActive = false, contextWarning = null, keepOpen = false, turnActive = false, value = "" }: { value?: string; dropActive?: boolean; contextWarning?: string | null; keepOpen?: boolean; turnActive?: boolean } = $props();
</script>
<Composer ariaLabel="Test composer" inputId="test-prompt" bind:value {dropActive} {contextWarning} {keepOpen} {turnActive} onsubmit={() => {}}>
  {#snippet left()}<button type="button">Tools</button>{/snippet}
  {#snippet right()}{/snippet}
</Composer>
<button type="button">Elsewhere</button>
