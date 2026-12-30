/**
 * The host's state in a word, as `HostControl` last read it.
 *
 * On a phone the host has no button of its own in the bar: it is a row in More.
 * The control still reads the state, so More and the button that opens it show
 * that reading instead of starting a second poll.
 */
export const hostSummary = $state<{ label: string; tone: string; trouble: string }>({
  label: "", tone: "neutral", trouble: "",
});

/** Asks the mounted host control to open its panel. */
export const OPEN_HOST = "raiker:open-host";
