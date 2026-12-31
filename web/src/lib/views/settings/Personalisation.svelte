<script lang="ts">
  import { explain } from "../../explain";
  import GlobalInstructionFile from "./GlobalInstructionFile.svelte";
  import Personas from "./Personas.svelte";
  import Icon from "../../components/Icon.svelte";
  import { WEATHER_LOCATION_KEY } from "../../environment";
  import { ACCENTS, type Accent } from "../../accent";
  import { ravenUrl, type IconChoice, type ThemeChoice } from "../../theme";
  import { SEND_KEY_SETTING, modifierName, sendKeyFrom } from "../../sendKey";

  /*
   * The page an owner changes in a
   * second, and the tuning they change once.
   *
   * Theme is why anyone opens this page, and it sat level with two controls
   * that ask the owner to have an opinion about interface density and about a
   * typeface. Density and font are under a disclosure now: still here, still
   * reversible, still previewed — one fold away instead of in front of the
   * choice everybody came for.
   *
   * The default weather location arrives from General in the same pass. It is
   * optional, it never affects the runtime, and it belongs with the other
   * preferences about the answers Raiker gives rather than with the time zone
   * every turn is told.
   */

  /*
   * Every choice here is a preview until Save. Theme is
   * held by Settings beside the rest of the draft (it is kept on this device,
   * not the account), so Discard puts all three back together.
   */
  let {
    settings,
    save,
    theme,
    chooseTheme,
    iconChoice = "theme",
    chooseIcon = () => {},
    accent = "blue",
    chooseAccent = () => {},
  }: {
    settings: Record<string, unknown>;
    save: (p: Record<string, unknown>) => void;
    theme: ThemeChoice;
    chooseTheme: (value: ThemeChoice) => void;
    iconChoice?: IconChoice;
    chooseIcon?: (value: IconChoice) => void;
    accent?: Accent;
    chooseAccent?: (value: Accent) => void;
  } = $props();

  const ICON_OPTIONS = [
    { value: "theme", label: "Follow theme" },
    { value: "light", label: "Always light" },
    { value: "dark", label: "Always dark" },
  ] as const;

  const THEME_OPTIONS: { value: ThemeChoice; label: string }[] = [
    { value: "light", label: "Light" },
    { value: "dark", label: "Dark" },
    { value: "system", label: "System" },
  ];
  // A stored value this build does not offer reads as the default, which is
  // also what the shell applies for it.
  const spacing = $derived(
    ["compact", "comfortable", "spacious"].includes(settings["personalisation.spacing"] as string)
      ? (settings["personalisation.spacing"] as string)
      : "comfortable",
  );
  const font = $derived(
    ["sans", "system", "mono"].includes(settings["personalisation.font"] as string)
      ? (settings["personalisation.font"] as string)
      : "sans",
  );
  // Chat text has its own size, apart from the interface's.
  const chatTextSize = $derived(
    ["100", "110", "125", "140"].includes(settings["personalisation.chat_text_size"] as string)
      ? (settings["personalisation.chat_text_size"] as string)
      : "100",
  );
  // Which key sends a prompt.
  const sendKey = $derived(sendKeyFrom(settings));
  const weatherLocation = $derived((settings[WEATHER_LOCATION_KEY] as string) ?? "");
  /** Open when the owner has tuned either of them, so a non-default is never hidden. */
  const tuned = $derived(spacing !== "comfortable" || font !== "sans");
  /**
   * Once the owner opens or closes it, that is where it stays. Bound to `tuned`
   * alone, choosing *Comfortable* inside it — the default — closed the
   * disclosure under the owner's pointer.
   */
  let disclosure = $state<boolean | null>(null);
  const tuningOpen = $derived(disclosure ?? tuned);

  // Density as a named mode with its consequence stated, rather than a
  // "Layout spacing" dropdown whose effect an owner had to discover by trying
  // it. The three options now reach control padding and row height as well as
  // the spacing scale, which is the part that makes Compact visible in a long
  // table instead of only in the gaps between cards.
  const DENSITY_OPTIONS: { value: string; label: string; detail: string }[] = [
    { value: "compact", label: "Compact", detail: "More rows on screen. Best for scanning tables and long lists." },
    { value: "comfortable", label: "Comfortable", detail: "The default. Balanced for reading and for acting." },
    { value: "spacious", label: "Spacious", detail: "More air around every control. Easiest on a touch screen." },
  ];
</script>

<header class="section-heading">
  <h2>Personalisation</h2>
  <p use:explain>Choose how Raiker looks and how much information fits on screen.</p>
  <!-- Said where the choice is made, because
       "personalisation" reads as if it might shape the assistant too. -->
  <p use:explain class="note">
    Each choice shows at once and is kept when you save; Discard puts back what you had.
    Appearance changes only how Raiker looks. Personas shape how it answers when you pick one with @;
    nothing here changes what Raiker may do.
  </p>
</header>

<div class="appearance-options">
<section class="settings-card">
  <div class="card-heading"><h3>Theme</h3><p use:explain>Choose a light or dark appearance, or follow your device. Theme and accent colour are kept on this device. In dark, Blue keeps gold main buttons; the other colours apply to buttons too.</p></div>
  <div class="row" role="radiogroup" aria-label="Theme">
    {#each THEME_OPTIONS as option (option.value)}
      <button
        type="button"
        class="opt"
        class:selected={theme === option.value}
        role="radio"
        aria-checked={theme === option.value}
        onclick={() => chooseTheme(option.value)}
      >
        <Icon name={option.value === "light" ? "sun" : option.value === "dark" ? "moon" : "system"} size="md" />
        {option.label}
      </button>
    {/each}
  </div>
  <div class="row" role="radiogroup" aria-label="Accent colour">
    {#each ACCENTS as option (option.value)}
      <button type="button" class="opt" class:selected={accent === option.value} role="radio" aria-checked={accent === option.value} onclick={() => chooseAccent(option.value)}>
        <span class="swatch" data-accent-swatch={option.value} aria-hidden="true"></span>
        {option.label}
      </button>
    {/each}
  </div>
</section>

<section class="settings-card">
  <div class="card-heading">
    <h3>Raiker icon</h3>
    <p use:explain>Match the raven to your theme or keep one version on this device. Installed shortcuts may keep their original icon.</p>
  </div>
  <div class="row" role="radiogroup" aria-label="Raiker icon">
    {#each ICON_OPTIONS as option (option.value)}
      <button type="button" class="opt raven" class:selected={iconChoice === option.value}
        role="radio" aria-checked={iconChoice === option.value} onclick={() => chooseIcon(option.value)}>
        <span class="preview" aria-hidden="true">
          {#if option.value !== "dark"}<img data-raven="light" src={ravenUrl("light")} alt="" width="40" height="40" />{/if}
          {#if option.value !== "light"}<img data-raven="dark" src={ravenUrl("dark")} alt="" width="40" height="40" />{/if}
        </span>
        {option.label}
      </button>
    {/each}
  </div>
</section>
</div>

<section class="settings-card">
  <div class="card-heading"><h3>Conversation text</h3><p use:explain>The size of messages in Chat, separate from the rest of Raiker.</p></div>
  <label>
    <span>Chat text size</span>
    <select
      class="settings-select"
      aria-label="Chat text size"
      value={chatTextSize}
      onchange={(e) => save({ "personalisation.chat_text_size": e.currentTarget.value })}
    >
      <option value="100">100% (default)</option>
      <option value="110">110%</option>
      <option value="125">125%</option>
      <option value="140">140%</option>
    </select>
  </label>
  <label>
    <span>Send with</span>
    <small use:explain>Writing long instructions? With {modifierName()} + Enter, Enter only starts a new line.</small>
    <select
      class="settings-select"
      aria-label="Send with"
      value={sendKey}
      onchange={(e) => save({ [SEND_KEY_SETTING]: e.currentTarget.value })}
    >
      <option value="enter">Enter (default)</option>
      <option value="mod_enter">{modifierName()} + Enter</option>
    </select>
  </label>
  <label class="check">
    <input
      class="switch-input" type="checkbox"
      checked={settings["personalisation.turn_summary"] !== "off"}
      onchange={(e) => save({ "personalisation.turn_summary": e.currentTarget.checked ? "on" : "off" })}
    />
    <span>Show a one-line summary after a turn that read, changed or sent something</span>
  </label>
</section>

<section class="settings-card">
  <div class="card-heading"><h3>Weather</h3><p>Optional.</p></div>
  <label>
    <span>Default weather location</span>
    <small>
      Used only when you ask about the weather without naming a place: Raiker then sends it
      to Open-Meteo to look it up. Models are told only that you set one, never the place,
      and Raiker never works one out from your network address.
    </small>
    <input
      class="settings-input"
      type="text"
      aria-label="Default weather location"
      placeholder="London, United Kingdom"
      value={weatherLocation}
      onchange={(e) => save({ [WEATHER_LOCATION_KEY]: e.currentTarget.value.trim() })}
    />
  </label>
</section>

<section class="settings-card">
  <details class="tuning" open={tuningOpen} ontoggle={(event) => (disclosure = event.currentTarget.open)}>
    <summary>
      <span class="summary-title">Layout &amp; type</span>
      <span class="summary-hint">Density and typeface</span>
    </summary>
  <div class="density" role="radiogroup" aria-label="Density">
    <p class="density-lead">Density</p>
    <div class="density-options">
      {#each DENSITY_OPTIONS as option (option.value)}
        <button
          type="button"
          class="density-opt"
          class:selected={spacing === option.value}
          role="radio"
          aria-checked={spacing === option.value}
          onclick={() => save({ "personalisation.spacing": option.value })}
        >
          <span class="density-preview" data-density={option.value} aria-hidden="true">
            <i></i><i></i><i></i>
          </span>
          <strong>{option.label}</strong>
          <small>{option.detail}</small>
        </button>
      {/each}
    </div>
  </div>
  <label>
    <span>Font</span>
    <small use:explain>Choose the typeface used across the interface.</small>
    <select class="settings-select" aria-label="Font" value={font} onchange={(e) => save({ "personalisation.font": e.currentTarget.value })}>
      <option value="sans">Inter (default)</option>
      <option value="system">System</option>
      <option value="mono">Monospace</option>
    </select>
  </label>
  </details>
</section>

<!-- The owner's `@` personas. -->
<Personas />

<!-- RAIKER.md — the account's own global instruction file. -->
<GlobalInstructionFile />

<style>
  .section-heading { margin-bottom:var(--space-4); }
  .section-heading h2,.card-heading h3 { margin:0; }
  .section-heading p,.card-heading p { color:var(--text-2); margin:.3rem 0 0; }
  .section-heading .note { font-size: var(--text-sm); color: var(--text-3); }
  .row {
    display: flex;
    gap: var(--space-2);
    margin-top:var(--space-5);
    flex-wrap:wrap;
  }
  .opt {
    display: flex;
    align-items: center;
    gap: var(--space-1);
    padding: 0.2rem var(--space-3);
    border: 1px solid transparent;
    min-height:var(--control-min-h);
    border-radius: var(--r-md);
    background: var(--control-fill);
    color:var(--text-1);
    font:inherit;
    cursor: pointer;
  }
  .raven { flex-direction: column; padding-block: var(--space-2); min-width: 8rem; gap: var(--space-2); }
  .raven.selected { background: var(--accent-soft); box-shadow: inset 0 0 0 1px var(--accent); }
  .preview { display: flex; gap: var(--space-1); }
  .swatch { width: 0.9rem; height: 0.9rem; border-radius: 50%; background: var(--persona-blue); }
  .swatch[data-accent-swatch="green"] { background: var(--persona-green); }
  .swatch[data-accent-swatch="violet"] { background: var(--persona-violet); }
  .swatch[data-accent-swatch="rose"] { background: var(--persona-rose); }
  .opt.selected {
    border-color: var(--accent);
  }
  label {
    display:grid;
    gap:.3rem;
    max-width:34rem;
    margin-top:var(--space-5);
    font-weight:500;
  }
  label small { color:var(--text-2); font-weight:400; }
  .settings-select { justify-self:start; min-width:12rem; }
  .opt:focus-visible,.density-opt:focus-visible { outline:3px solid var(--focus-ring); outline-offset:2px; }

  /* Each option shows what it does. Three stacked rows at that mode's own row
     height is the smallest honest preview of a density setting — a name and a
     sentence still leave the owner to try it and see. */
  .density { margin-top: var(--space-5); }
  .density-lead { font-weight: 500; margin: 0 0 .3rem; }
  .density-options { display: grid; gap: var(--space-2); grid-template-columns: repeat(auto-fit, minmax(11rem, 1fr)); }
  .density-opt {
    display: grid; gap: .2rem; text-align: left;
    padding: var(--space-3); border: 1px solid transparent; border-radius: var(--r-md);
    background: var(--control-fill); color: var(--text-1); font: inherit; cursor: pointer;
    transition: border-color var(--motion-fast) var(--ease), background var(--motion-fast) var(--ease);
  }
  .density-opt:hover { border-color: var(--border-strong); }
  .density-opt.selected { border-color: var(--accent); background: var(--accent-soft); }
  .density-opt small { color: var(--text-2); font-weight: 400; font-size: var(--text-xs); }
  .density-preview { display: grid; gap: 3px; margin-bottom: .4rem; }
  .density-preview i { display: block; height: 6px; border-radius: 2px; background: var(--neutral-border); }
  .density-preview[data-density="compact"] { gap: 2px; }
  .density-preview[data-density="spacious"] { gap: 6px; }
  .density-preview i:last-child { width: 62%; }

  /* The fold. A summary that reads as a card heading, so
     the page keeps one shape whether the section is open or closed. */
  .tuning > summary {
    display: flex;
    align-items: baseline;
    gap: var(--space-2);
    flex-wrap: wrap;
    cursor: pointer;
    list-style: none;
  }
  .tuning > summary::-webkit-details-marker { display: none; }
  .tuning > summary::before {
    content: "";
    width: 0; height: 0;
    border-inline-start: 5px solid var(--text-3);
    border-block: 4px solid transparent;
    transition: transform var(--motion-fast) var(--ease);
  }
  .tuning[open] > summary::before { transform: rotate(90deg); }
  .tuning > summary:focus-visible { outline: 3px solid var(--focus-ring); outline-offset: 2px; }
  .summary-title { font-weight: 500; }
  .summary-hint { color: var(--text-2); font-size: var(--text-sm); }
  .settings-input {
    width: 100%; min-height: 44px; padding: 0 .8rem;
    border: 1px solid var(--border-strong); border-radius: var(--r-md);
    background: var(--surface); color: var(--text-1); font: inherit; box-sizing: border-box;
  }
  .settings-input:focus-visible { outline: 3px solid var(--focus-ring); outline-offset: 2px; }
  label.check { display: flex; flex-direction: row; align-items: flex-start; gap: var(--space-2); }
  label.check input { margin-top: 3px; }
  .appearance-options { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 25rem), 1fr)); column-gap: var(--space-3); }
  @media (min-width: 75rem) and (max-height: 56.25rem) {
    .settings-card { padding-block: var(--space-2); margin-bottom: var(--space-2); }
    .row, label, .density { margin-top: var(--space-2); }
    .density-opt { padding: var(--space-2); }
  }
</style>
