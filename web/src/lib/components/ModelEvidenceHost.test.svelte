<!-- Test only: replaces the profile object while the choice stays the same. -->
<script lang="ts">
  import ModelEvidence from "./ModelEvidence.svelte";
  let { problemOnly = false }: { problemOnly?: boolean } = $props();
  let profile = $state.raw({ id: "p", model: "m" });
</script>

<button onclick={() => (profile = { ...profile })}>refresh list</button>
<ModelEvidence profileId={profile.id} model={profile.model} {problemOnly} />
