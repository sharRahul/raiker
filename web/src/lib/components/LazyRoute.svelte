<script lang="ts">
  /**
   * Mounts one code-split route.
   *
   * A route already in the module cache renders on the same tick, so navigating
   * back and forth never flashes. Only the very first visit to a route whose
   * chunk has not been prefetched yet can await, and that window is deliberately
   * silent rather than filled with a spinner: a skeleton that appears for 30 ms
   * is more disruptive than nothing appearing for 30 ms.
   *
   * 2026-12-14 sweep — but a slow host left Connections blank for over two
   * seconds, with nothing to say the page was coming. A quiet line now
   * appears once the wait passes SLOW_MS; a fast load still shows nothing.
   */
  import {
    loadRoute,
    peekRoute,
    type LazyRouteId,
    type RouteComponent,
  } from "../routeComponents";

  let {
    route,
    props = {},
  }: { route: LazyRouteId; props?: Record<string, unknown> } = $props();

  let loaded = $state<RouteComponent | null>(null);
  let failed = $state(false);
  let slow = $state(false);
  const SLOW_MS = 400;

  $effect(() => {
    const requested = route;
    const cached = peekRoute(requested);
    if (cached !== null) {
      loaded = cached;
      failed = false;
      return;
    }
    loaded = null;
    failed = false;
    slow = false;
    let current = true;
    const timer = setTimeout(() => {
      if (current) slow = true;
    }, SLOW_MS);
    void loadRoute(requested)
      .then((component) => {
        // A route the owner has already navigated away from must not replace
        // whatever they are looking at now.
        if (current && route === requested) loaded = component;
      })
      .catch(() => {
        if (current && route === requested) failed = true;
      });
    return () => {
      current = false;
      clearTimeout(timer);
    };
  });

  const Loaded = $derived(loaded);
</script>

{#if Loaded !== null}
  <Loaded {...props} />
{:else if failed}
  <section class="route-error" role="alert">
    <h2>This page could not be loaded</h2>
    <p>
      Raiker may have been updated or restarted while this was open. Reload to carry on.
    </p>
    <!-- Opened from a Home Screen there is no browser button to reload with. -->
    <button type="button" class="btn btn-primary" onclick={() => window.location.reload()}>Reload</button>
  </section>
{:else if slow}
  <p class="route-wait" role="status">Opening this page…</p>
{/if}

<style>
  .route-wait {
    margin: var(--space-5);
    color: var(--text-2);
    font-size: var(--text-sm);
  }
  /* A page's own area stretches what is in it; this is a message, not a page. */
  .route-error {
    align-self: start;
    height: max-content;
    padding: var(--space-5);
    border: 1px solid var(--warn-border);
    border-radius: var(--r-md);
    background: var(--warn-soft);
  }
  .route-error h2 {
    margin: 0 0 var(--space-2);
  }
  .route-error p {
    margin: 0 0 var(--space-4);
    color: var(--text-2);
  }
</style>
