<script lang="ts">
  import { api, ApiError, type ElicitationField, type ElicitationQuestion } from "../api";
  import { knownReasonCopy } from "../reasonCodes";

  /**
   * A connected server's question, asked mid-call (MCP elicitation).
   *
   * Shown in the conversation whose turn made the call, while that turn runs.
   * The card names the server, so it is never read as Raiker asking, and says
   * where the answers go: to that server and nowhere else. Answering grants
   * nothing; the call it belongs to was already decided. Raiker never shows a
   * form that asks for a password, key or card number (the server is told no
   * without the owner being asked).
   *
   * URL mode (2026-12-14): the server asks the owner to open a page, such as a
   * sign-in. The card shows the whole address with its site called out, and
   * opens it only when the owner chooses, in a new tab with no opener and no
   * referrer. The address never reaches the model.
   */
  let { sessionId, active }: { sessionId: string | null; active: boolean } = $props();

  const POLL_MS = 1500;
  let questions = $state<ElicitationQuestion[]>([]);
  let values = $state<Record<string, Record<string, unknown>>>({});
  let errors = $state<Record<string, string>>({});
  let sending = $state<string | null>(null);
  /** A question that ended before its answer arrived, said once in plain words. */
  let ended = $state<string | null>(null);

  async function poll(id: string): Promise<void> {
    try {
      const found = (await api.elicitations(id)).questions;
      questions = found;
      for (const question of found) {
        if (values[question.question_id] !== undefined) continue;
        const start: Record<string, unknown> = {};
        for (const field of question.fields) {
          if (field.default !== null && field.default !== undefined) start[field.name] = field.default;
          else if (field.kind === "multi") start[field.name] = [];
        }
        values[question.question_id] = start;
      }
    } catch {
      // A failed read is retried on the next tick; the server waits.
    }
  }

  $effect(() => {
    const id = sessionId;
    if (!active || id === null) {
      questions = [];
      return;
    }
    void poll(id);
    const timer = setInterval(() => void poll(id), POLL_MS);
    return () => clearInterval(timer);
  });

  function content(question: ElicitationQuestion): Record<string, unknown> {
    const out: Record<string, unknown> = {};
    for (const field of question.fields) {
      const value = values[question.question_id]?.[field.name];
      if (value === undefined || value === "" || (Array.isArray(value) && value.length === 0)) continue;
      out[field.name] = field.kind === "number" || field.kind === "integer" ? Number(value) : value;
    }
    return out;
  }

  async function reply(question: ElicitationQuestion, action: "accept" | "decline" | "cancel") {
    sending = question.question_id;
    delete errors[question.question_id];
    try {
      await api.answerElicitation(question.question_id, action, action === "accept" ? content(question) : undefined);
      questions = questions.filter((item) => item.question_id !== question.question_id);
    } catch (e) {
      const code = e instanceof ApiError ? e.reasonCode : null;
      if (code === "elicitation_not_found") {
        // The server stopped waiting (it expired) before this answer landed.
        // Raiker only reports an answer as sent when the call received it.
        questions = questions.filter((item) => item.question_id !== question.question_id);
        ended = `${question.server} stopped waiting before your answer arrived, so it was not sent. The server was told no answer was given.`;
      } else {
        errors[question.question_id] = knownReasonCopy(code)?.plain ?? "The answer did not reach the server. Try again.";
      }
    } finally {
      sending = null;
    }
  }

  function siteOf(url: string): string {
    try {
      return new URL(url).host;
    } catch {
      return url;
    }
  }

  function openPage(question: ElicitationQuestion) {
    if (!question.url) return;
    window.open(question.url, "_blank", "noopener,noreferrer");
    void reply(question, "accept");
  }

  function inputType(field: ElicitationField): string {
    if (field.kind === "number" || field.kind === "integer") return "number";
    if (field.format === "email") return "email";
    if (field.format === "uri") return "url";
    if (field.format === "date") return "date";
    if (field.format === "date-time") return "datetime-local";
    return "text";
  }

  function toggle(question: ElicitationQuestion, field: ElicitationField, option: unknown, on: boolean) {
    const current = (values[question.question_id][field.name] as unknown[] | undefined) ?? [];
    values[question.question_id][field.name] = on ? [...current, option] : current.filter((item) => item !== option);
  }
</script>

{#if ended}
  <p class="ended" role="status">
    {ended}
    <button type="button" class="btn btn-ghost btn-sm" onclick={() => (ended = null)}>Dismiss</button>
  </p>
{/if}
{#each questions as question (question.question_id)}
  {@const fieldId = (name: string) => `elicit-${question.question_id}-${name}`}
  <section class="server-question" aria-label={`${question.server} asks`}>
    <header>
      <strong>{question.server} asks</strong>
      <span class="where">Your answers go to {question.server} only. Raiker does not keep them.</span>
      <span class="expires">It waits about {Math.max(1, Math.ceil(question.expires_in_s / 60))} min for an answer, then carries on without one.</span>
    </header>
    {#if question.message}<p class="message">{question.message}</p>{/if}
    {#if question.mode === "url" && question.url}
      <p class="site">Opens a page on <strong>{siteOf(question.url)}</strong></p>
      <p class="address"><code>{question.url}</code></p>
      <p class="hint">Check the site before you open it. Anything you enter there goes to that site, not to Raiker.</p>
      {#if errors[question.question_id]}<p class="error" role="alert">{errors[question.question_id]}</p>{/if}
      <div class="actions">
        <button type="button" class="btn btn-primary btn-sm" disabled={sending === question.question_id} onclick={() => openPage(question)}>Open page</button>
        <button type="button" class="btn btn-ghost btn-sm" disabled={sending === question.question_id} onclick={() => void reply(question, "decline")}>Don't open</button>
        <button type="button" class="btn btn-ghost btn-sm" disabled={sending === question.question_id} onclick={() => void reply(question, "cancel")}>Not now</button>
      </div>
    {:else}
    <form onsubmit={(event) => { event.preventDefault(); void reply(question, "accept"); }}>
      {#each question.fields as field (field.name)}
        <div class="field">
          {#if field.kind === "boolean"}
            <label>
              <input type="checkbox" bind:checked={
                () => values[question.question_id][field.name] === true,
                (on) => (values[question.question_id][field.name] = on)
              } />
              {field.label}{#if field.required}<span class="req"> (required)</span>{/if}
            </label>
          {:else if field.kind === "enum"}
            <label for={fieldId(field.name)}>{field.label}{#if field.required}<span class="req"> (required)</span>{/if}</label>
            <select id={fieldId(field.name)} bind:value={values[question.question_id][field.name]}>
              {#if !field.required}<option value={undefined}>—</option>{/if}
              {#each field.options as option (option.value)}<option value={option.value}>{option.label}</option>{/each}
            </select>
          {:else if field.kind === "multi"}
            <fieldset>
              <legend>{field.label}{#if field.required}<span class="req"> (required)</span>{/if}</legend>
              {#each field.options as option (option.value)}
                <label>
                  <input
                    type="checkbox"
                    checked={((values[question.question_id][field.name] as unknown[]) ?? []).includes(option.value)}
                    onchange={(event) => toggle(question, field, option.value, event.currentTarget.checked)}
                  />
                  {option.label}
                </label>
              {/each}
            </fieldset>
          {:else}
            <label for={fieldId(field.name)}>{field.label}{#if field.required}<span class="req"> (required)</span>{/if}</label>
            <input
              id={fieldId(field.name)}
              type={inputType(field)}
              step={field.kind === "integer" ? 1 : "any"}
              min={field.minimum ?? undefined}
              max={field.maximum ?? undefined}
              bind:value={values[question.question_id][field.name]}
            />
          {/if}
          {#if field.description}<p class="hint">{field.description}</p>{/if}
        </div>
      {/each}
      {#if errors[question.question_id]}<p class="error" role="alert">{errors[question.question_id]}</p>{/if}
      <div class="actions">
        <button type="submit" class="btn btn-primary btn-sm" disabled={sending === question.question_id}>Send answer</button>
        <button type="button" class="btn btn-ghost btn-sm" disabled={sending === question.question_id} onclick={() => void reply(question, "decline")}>Don't answer</button>
        <button type="button" class="btn btn-ghost btn-sm" disabled={sending === question.question_id} onclick={() => void reply(question, "cancel")}>Not now</button>
      </div>
    </form>
    {/if}
  </section>
{/each}

<style>
  .server-question {
    margin: var(--space-3) 0;
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--accent-border);
    border-radius: var(--r-md);
    background: var(--accent-soft);
  }
  header {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
  }
  .where,
  .hint {
    color: var(--text-2);
    font-size: var(--text-sm);
    margin: 0;
  }
  .message {
    margin: var(--space-2) 0;
  }
  .site {
    margin: var(--space-2) 0 var(--space-1);
  }
  .address {
    margin: 0 0 var(--space-2);
    overflow-wrap: anywhere;
  }
  .address code {
    font-size: var(--text-sm);
  }
  .field {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    margin-bottom: var(--space-2);
  }
  fieldset {
    border: 0;
    margin: 0;
    padding: 0;
  }
  .req {
    color: var(--text-2);
    font-weight: 400;
  }
  .ended { margin: 0 0 var(--space-2); color: var(--text-2); font-size: var(--text-sm); }
  .expires { color: var(--text-3); font-size: var(--text-2xs); }
  .error {
    color: var(--danger);
    font-size: var(--text-sm);
  }
  .actions {
    display: flex;
    gap: var(--space-2);
  }
</style>
