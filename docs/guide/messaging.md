# Messaging

**Connections → Channels** (messaging) is where Raiker meets you somewhere other than this browser.

It is a tab of its own beside **Services**, **Discover** and **Advanced**. Those hold things
the agent *uses*. A channel is the opposite direction: a place a person writes
to Raiker from. That is a different kind of thing, and it is the one place where
content Raiker did not ask for enters a turn — so it has its own tab and its own
contract. The tab lists the channels you have linked, with the chosen one's
detail beside it; **Add channel** opens a dialog with every channel Raiker can
link.

A channel is the one place where content Raiker did not ask for enters a turn.
That content is defined: **untrusted content with a named sender who is not you.**
Never a prompt. Never able to enable a capability, widen an approval mode, or
approve anything. Trust comes from the pairing record, never from anything inside
the message.

**Add channel** lists the channels Raiker can carry (Telegram, Discord, Slack,
Signal and a webhook) and lets you **pair** one. Pairing does not
switch it on and does not trust anyone — linked, enabled and trusted are three
separate facts, and the page shows them separately:

- **Pair** stores the link, switched off, with whatever sender allowlist you gave
  it. A profile that accepts inbound messages cannot be paired without one.
- **Turn on** is a second decision.
- **Send a test delivery** runs the *same governed path* a real delivery takes —
  the capability gate, the decision mode, the egress allowlist and the audit
  event all apply. It is not a shortcut that proves nothing. It asks for no
  address: it goes where the channel delivers (below), and it runs on a paired
  channel that is still off, because you test before you turn it on.
- **Delivery address** (the webhook channel) is where every delivery on it goes,
  tests included — set once on the channel, never typed into a test, and never
  named by anything else. Use `https://`, or `http://` only to this machine or
  your own network, with no username or password in it; the page shows its host
  and whether that host is on the egress allowlist. Changing it forgets the last
  test. Telegram has no address to set: it delivers to your own chat.
- **Senders** edits the allowlist after pairing.
- **Pause** (on a channel that is on) contains it without losing anything: a
  message from an allowed sender is still received and recorded — its receipt
  reads *Kept while paused — nothing started* — but it starts no work, and
  nothing is delivered to or relayed through the channel, tests included, until
  **Resume**. **Turn off** refuses messages instead.
- Every change on this page applies only to the channel as the page shows it.
  If another tab changed it since this page loaded — removed a sender, say —
  nothing is changed, the page says so and shows the current settings, so a
  stale page cannot put an old allowlist back.
- **Unpair** deletes the link. Both the outbound executor and the inbound
  receiver read that record, so unpairing is what actually stops the channel.
- **Routing** chooses `record_only`, a normal owner turn, a tool-free side
  question, or an interrupt/steer bound to one conversation — chosen by its
  title from your recent chats. **You on this channel** names which allowed
  sender is you. The pairing stores this choice; message content cannot choose
  it.

- **Persona** makes turns from this channel answer as one of your personas, with
  only the tools it keeps. They use your default model. If the persona is
  missing, the message is recorded and no turn starts.
- **Tools it may use** limits turns from this channel to one of your
  [toolsets](permissions-and-runtime-modes.md#toolsets). If the conversation a
  message lands in has a toolset too, only tools in both are offered. A toolset
  that cannot be read leaves the turn with no optional tools.

Four things are fail-closed or off by default, and each has its own remedy, so
the page reports them one by one rather than as a single "ready":

| Gate | What it is | Where you change it |
|---|---|---|
| Capability | `external_channel_runtime` | Permissions |
| Egress | Saving a bot token opens that service's own host. Anything else needs `RAIKER_CHANNEL_EGRESS_ALLOWLIST`, which is the whole list once set | The channel, or your environment |
| Signing | `RAIKER_CHANNEL_OUTBOUND_SECRET` — unset means unsigned, not refused | Your environment |
| Inbound secret | `RAIKER_CHANNEL_INBOUND_SECRET`, for webhooks — unset means refuse | Your environment |

A fifth row states the **inbound budget**: 60 messages per sender per minute by
default, `RAIKER_CHANNEL_INBOUND_RATE` to change it. Allowlisting says *who* may
speak; the budget says how often, and they are different questions — a sender
that goes over is refused and the refusal is recorded, so a channel that goes
quiet is answerable from Diagnostics rather than a mystery.

`record_only` is the default and keeps the message quarantined. A routed message
is still structurally untrusted data: it never occupies the owner's instruction
slot and cannot raise authority. New turns and interrupts require the exact
owner identity stored on the pairing; side questions have no tool budget.
Accepted, routed, and rejected messages appear in Diagnostics → Activity.

Approval response is separately off. When you turn it on for a Telegram or
Signal channel, a turn you started from that chat that stops on an approval
tells the chat what it is waiting on, with a code for each request:
*reply "approve chr_…" or "deny chr_…"*. Only your own reply with that exact
code answers it, once; a bare "yes" or "approve" is an ordinary message and
answers nothing, and another sender's reply is never taken. Critical approvals
and connector writes are named in the message but must be answered in Raiker.
The structured approval-response route accepts the same bound owner and one
exact pending relay/action pair, once.
Full contract: [`docs/architecture/CHANNELS_SPEC.md`](../architecture/CHANNELS_SPEC.md).

## Setting a channel up, in order

**Channels** leads the page. A channel that is not paired says how to pair it.
A paired channel shows its setup as six steps, each one a fact Raiker already
holds, and the first unfinished one is marked **Next** and carries its own
button:

1. **Connected** — paired with Raiker.
2. **Owner verified** — which allowed sender is you. Only you can start work or
   answer an approval from the channel.
3. **Allowed senders** — anyone not listed is refused and recorded; a side
   question or interrupt route also needs its conversation.
4. **Routing** — *Record only* until you change it.
5. **Test delivery** — set where it delivers, then send a test. A refusal says
   why (*the channel capability is off in Permissions*, *the host is not on the
   channel egress allowlist*).
6. **Turned on** — nothing is accepted or delivered until it is. A channel
   with somewhere to deliver — Telegram once you have chosen which sender is
   you, the webhook once it has a delivery address — turns on only after a test
   to that destination was delivered: Raiker cannot check a chat id or URL you
   typed, so the test is the check. Choosing a different owner, or a different
   address, forgets the last test. A channel with nowhere to deliver turns on
   without one.

**What this route does** states the stored route as what the receiver does with
it: whether direct messages and groups are both heard (Telegram), only direct
messages (Discord, Slack), or there is one caller (the webhook), that no @mention is needed, whether messages share one
conversation or each starts a new one, who may start work, what stops a bot
loop — Telegram updates written by a bot are ignored; on the webhook, which has
no such flag, a message that repeats one of Raiker's own recent replies, or the
same message a third time in ten minutes, is refused before it reaches a model
and its receipt says so — and where an answer goes.
Your own message is answered in your chat; see each platform below.

**Recent activity** lists each message and test with its stages as separate
facts — *received, accepted, queued, processed, reply queued, delivered,
failed* — so a finished turn is never read as a delivered reply. What Raiker
sends over a channel is listed too, as *Raiker sent a message*: its record is
written as *queued* before anything leaves, then *delivered* or *failed* with
the reason. It names the
sender by role (you, an allowed sender, a sender who is not allowed), never by
id, holds no message text, and links to the conversation a routed message
became. The last 200 per channel are kept, and unpairing keeps them.

**What this channel carries** is on every card, before setup: where a message
can come from, the longest reply the channel accepts, how it authenticates, and
what it does not carry. A Raiker channel is a governed text relay — threads,
streamed replies, pictures and files, reactions, edits, buttons and typing
indicators are not carried on any channel today. Replies can be up to 4,096
characters on Telegram, 20,000 on Discord, 39,000 on Slack, 8,000 on Signal and
32,000 on the webhook; a longer reply is refused with
that limit before anything is sent, never cut short. Discord takes 2,000
characters in one message, so a longer reply is sent as up to ten, split at line
ends, with code blocks closed and opened again. If Discord stops partway, the
receipt says only the first part arrived, and Raiker does not send it again.

## What a channel needs from your environment

Telegram, Discord and Slack each need one thing: a **bot token**. Paste it on
the channel and choose **Save token**. Raiker keeps it encrypted on this
computer, sends it only to that service, and never shows it again; you can
replace or remove it. Unpairing deletes it. Signal needs a linked number instead
([Signal](#signal)).

You can set the token in the host's environment instead. It then wins over a
saved one, is changed there, and needs the service's host on
`RAIKER_CHANNEL_EGRESS_ALLOWLIST`. For every variable the page shows its name,
what it is for, where to get it and **whether it is set**, never its value.

**Delivery environment**, at the foot of the page, is the host process's own
configuration read back: the outbound capability, the egress allowlist, HMAC
signing, the inbound secret and the per-sender rate limit.

Behind each sender's budget (`RAIKER_CHANNEL_INBOUND_RATE`, 60 a minute) sit
two more: one for the whole channel (`RAIKER_CHANNEL_INBOUND_CHANNEL_RATE`,
four times the sender's unless set) and one for every channel on the host
(`RAIKER_CHANNEL_INBOUND_GLOBAL_RATE`, ten times). A message over any of them
is refused 429 — `rate_limited`, `channel_rate_limited` or
`inbound_rate_limited` — and recorded; a message refused by the channel's
budget does not use up its sender's.

**A re-sent message is kept once.** A platform that got no answer in time sends
the same update again; Raiker remembers each update's own id for two days and
answers a repeat with the first message's receipt, starting nothing and
spending no budget. Telegram's `update_id` does this on its own; a webhook
caller that may retry sends an `Idempotency-Key` header (8–128 letters, digits,
`_ . : -`).

**A webhook sender can sign instead of sending the secret.** Send
`X-Raiker-Timestamp` (Unix seconds) and `X-Raiker-Signature: sha256=<hex>`, the
HMAC-SHA256 of the timestamp, a dot and the exact body, keyed by
`RAIKER_CHANNEL_INBOUND_SECRET`. The secret then never travels; a signature
more than five minutes from the host's clock is refused
(`channel_signature_expired`), a wrong one is refused
(`channel_signature_invalid`), and the same signed message sent again is a
repeat that starts nothing. Set `RAIKER_CHANNEL_INBOUND_REQUIRE_SIGNATURE=1` to
refuse unsigned webhook messages; **Delivery environment** says *Signed messages
· Accepted* or *Required*.

**What became of a delivery.** Every message Raiker sends over a channel has a
receipt written before it is sent. A delivered one shows the platform's own id
for it when the platform gave one (*Delivered · the channel's id for it is …*),
and a webhook delivery carries the receipt's id as `Idempotency-Key` (and
`delivery_id` in the body) so your receiver can drop a copy. One that failed, or
that Raiker was sending when the host stopped — *Outcome unknown*, settled when
the host next starts — goes on the channel's **Deliveries to review** list and
on Home's *Needs your attention*. Raiker never sends one again on its own: fix
what stopped it and send again from whatever asked, or check the channel first
if the outcome is unknown. **Mark reviewed** takes it off the list and changes
nothing else. A reply **held** because it carries sensitive information is on
the same list with **Send to chat** and **Discard**; Discard sends nothing and the
answer stays in its conversation.

All of these are set
outside the app and all five are real — they are below the channels because
connecting a messaging account should not begin with a briefing on them.

## Telegram

You need no public address: while the channel is on, Raiker asks Telegram
whether anything has arrived.

1. In Telegram, message **@BotFather**, send `/newbot` and copy the token.
2. In **Connections → Channels → Add channel → Telegram**, save the token.
3. Enter your numeric Telegram id as an allowed sender (message **@userinfobot**
   and it replies with it), then choose **Pair channel**.
4. Send your bot any message, so it may write to you.
5. Follow the six steps: choose yourself as the owner, a route, send a test and
   turn it on.

The channel's page says whether Raiker is **receiving**, and why not when it is
not.

**If you already run a webhook**, it keeps working at
`https://<your-host>/api/channels/channel.telegram/telegram` with
`RAIKER_CHANNEL_INBOUND_SECRET` as the secret you give `setWebhook`. Telegram
does not answer questions while a webhook is set, so the page says that a
webhook is active. Raiker never removes one you set. An update that is not a
message is acknowledged and dropped, because Telegram retries anything it gets
no `2xx` for.

**Your own message is answered over Telegram.** When you write to Raiker on a
*New turn* or *Side question* route, the answer goes back to your chat once the
turn finishes — sent as its own governed delivery with its own receipt, so the
capability, a paused channel, the egress allowlist and the 4,096-character limit
still decide, and nothing is asked of you for an ordinary answer. An answer that
carries **sensitive information** — something Raiker would mask (a key, a token,
a private key, an email address) or a credential- or secret-like sentence — is
**held** instead: it waits on **Deliveries to review** with **Read it**, **Send
to chat** and **Discard**, and nothing is sent until you choose. A held reply is
not lost at a restart and not trimmed with old activity. Another allowed
sender's side question gets no reply over the channel, and a turn still waiting
on an approval sends nothing until it finishes in Raiker. The message's own
receipt says whether its reply was delivered, held, or did not go.

**The sender allowlist is Telegram user ids**, as strings: the numeric `id` on
`message.from`, not a @username. A username can be changed by its owner; an id
cannot. Once an allowed sender writes, Messaging shows the name they go by
beside the id — *@alex (4242)* — taken from their own message. It is a label
for you to recognise them by, never something Raiker decides by.

Messages to Telegram carry no Raiker signature: Telegram authenticates the
token in the request's address. That address is never logged or shown, because
the token is part of it.

## Discord

Raiker reads and answers **direct messages** with your bot. It never reads a
server.

1. In the [Discord developer portal](https://discord.com/developers/applications),
   choose **New Application**, open **Bot** and copy the token. Under
   **Privileged Gateway Intents**, turn on **Message Content Intent**.
2. Add the bot to a server you are in. Discord only lets a bot message people it
   shares a server with.
3. In **Add channel → Discord**, save the token and enter your numeric user id.
   In Discord, turn on **Settings → Advanced → Developer Mode**, then
   right-click your name and choose **Copy User ID**.
4. Pair it and follow the six steps.

Discord accepts replies up to 2,000 characters. A longer answer is not split: it
stays in Raiker, and the receipt says why.

## Slack

Raiker reads and answers **direct messages** with your app. It never reads a
channel.

1. At [api.slack.com/apps](https://api.slack.com/apps), create an app. Under
   **OAuth & Permissions**, add the bot scopes `chat:write`, `im:write` and
   `im:history`. Under **App Home**, let people send messages to the app.
2. Install it to your workspace and copy the **Bot User OAuth Token**
   (`xoxb-…`).
3. In **Add channel → Slack**, save the token and enter your member id: open
   your Slack profile, choose the three dots, then **Copy member ID**.
4. Pair it and follow the six steps.

Discord and Slack are asked every three seconds, so a message can take that
long to be seen. After ten quiet minutes they are asked every ten seconds, until
the next message. With more than 20 allowed senders, 20 are asked at a time, so it
can take a few seconds more. If the service cannot find a sender's chat, Raiker
looks again after a minute, then less often, up to once an hour.

On Telegram, Discord and Slack, a message that arrives while Raiker is busy or
over its budget is not lost. Raiker tries it again, before the ones sent after
it. One that still fails after five tries is kept under **Messages not handled** on
its channel, and the chat goes on. **Try again** sends it through once more, with
today's settings. **Discard** deletes it. Unpairing the channel deletes what it kept.

## Signal

Signal has no bot API. Raiker joins your account the way Signal's own desktop
app does, **as a linked device**, through
[signal-cli](https://github.com/AsamK/signal-cli) on this computer. signal-cli
holds the device's keys; Raiker never does.

1. Install signal-cli: `brew install signal-cli` on macOS, or a release from its
   GitHub page on Linux and Windows. Raiker does not install it for you.
2. In **Connections → Channels**, choose **Add channel → Signal → Link Signal**.
3. In Signal on your phone, open **Settings → Linked devices**, link a new
   device and scan the code. The code works once, for five minutes. If this
   computer is already linked, choose **Use** beside the number instead.
4. Enter the allowed senders, pair, and follow the six steps.

Raiker then runs signal-cli itself, on this computer only, and restarts it with
Raiker. The number is kept encrypted, and saving it opens only signal-cli's own
address. **Stop using this number** stops signal-cli and forgets the number. To
unlink fully, also remove Raiker under **Linked devices** on your phone.

**Which number to write from.** To use one number for both, add your own number
to the allowed senders and write in **Note to Self**. Raiker reads that chat and
nothing else you send. With a second number for Raiker, message that number.

**What linking gives away.** signal-cli can read and send every message in your
account, and its local address has no sign-in, so another program on this
computer could use it while it runs. A web page cannot. Raiker reads only the
senders you allow.

### Running signal-cli yourself

Start it with `signal-cli --account +15551234567 daemon --http 127.0.0.1:8080`,
set these in Raiker's environment, and restart Raiker. Raiker then starts and
stops nothing.

| Variable | What it is |
|---|---|
| `RAIKER_SIGNAL_ACCOUNT` | The number signal-cli is linked as, in E.164 form (`+15551234567`). |
| `RAIKER_CHANNEL_EGRESS_ALLOWLIST` | Must contain the daemon's address, `127.0.0.1:8080` by default, or no reply leaves Raiker. |
| `RAIKER_SIGNAL_HTTP_URL` | Optional. Where the daemon listens. Defaults to `http://127.0.0.1:8080`. |

Raiker refuses a `RAIKER_SIGNAL_HTTP_URL` that is not `http://` on `127.0.0.1`,
`localhost` or `::1`, because anyone who can reach the daemon can send as you.

**Listening runs only while the channel is on.** The host connects to the
event stream while a Signal pairing is enabled and a number is linked. Until
then messages wait with Signal. It reconnects with backoff if the daemon stops. Each message then takes
the same path as Telegram and the webhook: the sender allowlist, the
per-sender budget, duplicate suppression, the loop guard, redaction, the audit
event and your stored route. Several kinds of envelope are never routed:
read and delivery receipts, typing notices, stories, empty messages, and
anything you send to other people from the linked account. An edited message is read as its new text.

**Your own message is answered over Signal**, exactly as on Telegram. The
answer goes back to your chat as its own governed delivery with its own
receipt, and an answer carrying sensitive information is held on
**Deliveries to review** until you send it. A reply is plain text up to Signal's
8,000-character limit; a longer one is refused with that limit rather than cut
short.

signal-cli answers HTTP `200` even when a send failed. Raiker reads its answer,
so an unregistered recipient, a refused send or Signal rate-limiting the
account is recorded as a failed delivery (`signal_recipient_failed`,
`signal_send_failed`, `signal_rate_limited`) rather than as delivered. A group
can be the recipient as `group:<groupId>`, and only when that id is on the
sender allowlist.

Attachments, reactions, typing indicators and reply quotes are not carried
yet. Raiker's channels are a governed text relay (see below).


## Recovering from an unavailable response

**Retry messaging** refreshes the profiles after a failed read. When a setup
write is not confirmed, its editor and draft stay open. Copy your entries before
leaving the page, then refresh and check what was saved before trying again.
Routing has **Retry conversations** when conversation choices cannot be read.
After an uncertain test or held reply, check delivery receipts before resending.

## Adding another platform

A channel type is one entry in `raiker/channels/adapters.py`, and it answers two
questions: what URL and body does a message become, and what did an inbound
payload actually say. A platform that must be asked for messages also needs a
reader in `raiker/channels/poll_bridge.py`. Everything that decides whether a message is *allowed* —
the capability gate, the egress allowlist, the pairing, the sender allowlist, the
per-sender budget, the redaction, the audit event, your stored routing choice —
lives outside the adapter and applies identically to every one of them. An
adapter cannot widen any of it, which is what makes adding one small.

An adapter stays that small on purpose. Streaming message edits, typing
indicators, media caches and inline keyboards belong to a chat client; a channel
is a governed relay carrying untrusted content, and each of those would need its
own governance answer before it could ship.
