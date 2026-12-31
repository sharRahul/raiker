# ADR-0007: Chat channels ask for messages, and keep their bot token encrypted

## Status

Accepted on 2026-12-29.

## Date

2026-12-29

## Context

Telegram reached Raiker by webhook only, which needs a public HTTPS address a
desktop does not have, and its token could only come from the host's
environment. Discord and Slack had profiles and no way to carry a message, yet
**Add channel** listed them beside the ones that worked.

## Decision

1. **The host asks; nothing calls it.** While a Telegram, Discord or Slack
   pairing is on, Raiker asks that service over HTTPS whether anything arrived
   (`raiker/channels/poll_bridge.py`). Telegram holds each question open;
   Discord and Slack are asked every three seconds, or every ten once nothing
   has been said for ten minutes. No port is opened, and no
   dependency is added: their streaming connections need a WebSocket client and,
   for Slack, a second token, for a gain of about a second.
2. **The pump decides nothing.** What arrives takes the path every channel
   takes: pairing, sender allowlist, budgets, duplicate suppression, the loop
   guard, redaction, the audit event and the stored route.
3. **Direct messages only on Discord and Slack.** Raiker reads the direct chat
   with each allowlisted sender. It never reads a server or a shared channel.
4. **A bot token may be saved in Raiker.** It is kept in the encrypted vault
   (`raiker/channels/secrets.py`), is written and removed only by a signed-in
   person, and is never returned by any read. A token in the environment wins.
   Unpairing deletes the saved one.
5. **Saving a token is consent to that service's one fixed host.** An
   environment token is not: it still needs `RAIKER_CHANNEL_EGRESS_ALLOWLIST`.
   When that variable is set it is the whole list, so an operator can always
   narrow what a saved token opened.
6. **A webhook the owner set is reported, not removed.** Telegram refuses
   questions while one exists; the channel says so.
7. **Add channel lists only what Raiker can carry.** Pairing any other type is
   refused (`channel_transport_unsupported`).
8. **Raiker may run signal-cli, and never installs it.** Signal has no bot API.
   The owner links a number by scanning a code
   (`raiker/channels/signal_host.py`); the number is kept as a token is, and
   saving it opens exactly the loopback port derived from it. Raiker starts
   signal-cli only on a port nothing else holds. A number or address in the
   environment means the owner runs it.
9. **A note to self is a message; anything else the owner sends is not.** This
   lets one number serve both. The number must still be an allowed sender.
10. **A long Discord reply is several messages and one delivery.** Ten at most.
    When one is refused after others arrived, the receipt says so
    (`channel_partly_delivered`) and nothing is sent again.
11. **A chat's place moves only past a message that is dealt with.** Accepted,
    refused for good, or not one to route. One refused for now holds its own
    chat and is read again; duplicate suppression makes a second reading safe.
    Telegram has one sequence for the whole bot, so there it holds every chat.
12. **A message that keeps failing is kept, not dropped.** After five tries it is
    stored, encrypted with the rest, for the owner to try again or discard, and
    its chat goes on. Only an allowed sender's words are kept. If it cannot be
    stored either, the database is what is failing, and the chat waits.
13. **Each chat's place is stored by itself.** It only moves forward, so trying an
    old message again, or discarding one, does not make a restart read it again.
    Telegram's is used for a day, as long as Telegram keeps an update; after
    that, running or not, it is dropped and a lower one may replace it. Places
    are written together about once a second, and at once for a message kept
    for the owner.
14. **A list of senders is never cut.** Discord and Slack are read 20 senders at a
    time, in turn; who is allowed is always the whole list.

## Consequences

- Turning off the pairing, the capability, the token or the host stops the
  traffic itself, because all four are read before every request.
- A message can take up to three seconds to be seen on Discord and Slack, or
  ten after a quiet spell.
- A reply longer than the channel's limit is refused, never cut short.
- While signal-cli runs, other programs on the computer can reach it, because
  its loopback address has no sign-in. The page says so before linking.
