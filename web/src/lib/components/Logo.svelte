<script lang="ts">
  import { iconTheme, ravenUrl } from "../theme";

  // A visible wordmark beside the raven already provides its accessible name.
  let { size = 28, label = "Raiker" }: { size?: number; label?: string } = $props();
</script>

<img
  class="logo"
  data-raven={$iconTheme}
  src={ravenUrl($iconTheme)}
  width={size}
  height={size}
  alt={label}
  draggable="false"
/>

<style>
  .logo {
    display: block;
    flex: none;
  }
</style>
