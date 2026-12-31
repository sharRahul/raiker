"""The bot tokens Raiker's outward channels sign in with, and where they are kept.

Telegram, Discord and Slack are each reached with a bot token. It can come from
the host's environment, as an operator provisions it, or be pasted into Raiker,
which keeps it in the encrypted connector vault. The environment wins when both
exist: a deployment that sets the variable has decided, and a page must not
quietly override it.

Saving a token in Raiker is also the owner's consent to reach *that provider's
one fixed host* (ADR-0007). Without it, a desktop owner who pasted a token would
still be refused by an empty egress allowlist they have no way to edit. The host
comes from the table below, never from the token, an argument or a message, and
an operator who sets ``RAIKER_CHANNEL_EGRESS_ALLOWLIST`` keeps the whole list.
"""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from raiker.storage.sqlite import SQLiteStore

#: The vault principal channel tokens are kept under: host configuration, not
#: one account's credential, because one listener serves the workspace.
VAULT_PRINCIPAL = "system:channels"

TELEGRAM_TOKEN = "RAIKER_TELEGRAM_BOT_TOKEN"  # noqa: S105 - a variable's name
DISCORD_TOKEN = "RAIKER_DISCORD_BOT_TOKEN"  # noqa: S105 - a variable's name
SLACK_TOKEN = "RAIKER_SLACK_BOT_TOKEN"  # noqa: S105 - a variable's name

#: The number signal-cli is linked as. Not a credential, but it names a person,
#: so it is kept with the tokens.
SIGNAL_NUMBER = "RAIKER_SIGNAL_ACCOUNT"

SecretSource = Literal["environment", "raiker"]


@dataclass(frozen=True)
class ChannelSecret:
    """One token a channel type signs in with, and the only host it is sent to."""

    name: str
    host: str
    #: What a real token looks like. It is checked before it is stored because
    #: Telegram's is placed in a URL path, where a stray ``/`` or ``?`` would
    #: change which address is called.
    shape: re.Pattern[str]


_SECRETS: dict[str, ChannelSecret] = {
    "telegram": ChannelSecret(
        TELEGRAM_TOKEN, "api.telegram.org", re.compile(r"[0-9]{3,20}:[A-Za-z0-9_-]{20,100}")
    ),
    "discord": ChannelSecret(
        DISCORD_TOKEN, "discord.com", re.compile(r"[A-Za-z0-9_-]{15,60}\.[A-Za-z0-9_-]{4,20}\.[A-Za-z0-9_-]{20,100}")
    ),
    "slack": ChannelSecret(SLACK_TOKEN, "slack.com", re.compile(r"xoxb-[A-Za-z0-9-]{20,250}")),
    # Its host is the daemon Raiker runs for this number (:func:`consented_hosts`).
    "signal": ChannelSecret(SIGNAL_NUMBER, "", re.compile(r"\+[1-9][0-9]{6,14}")),
}


def signal_port(number: str) -> int:
    """The loopback port Raiker's own daemon for this number listens on.

    Fixed for the number, so the one address a saved number opens is known
    without asking the process, and away from 8080, which others often use.
    """
    return 42_000 + int.from_bytes(hashlib.sha256(number.encode()).digest()[:4], "big") % 6_000


def secret_for(channel_type: str) -> ChannelSecret | None:
    """The token a channel type needs, or ``None`` for one that uses no token."""
    return _SECRETS.get(channel_type)


def storable(name: str) -> bool:
    """Whether Raiker can keep this variable's value for the owner."""
    return any(secret.name == name for secret in _SECRETS.values())


def _stored(store: SQLiteStore, channel_type: str) -> str:
    from raiker.runtime.connector_ecosystem import ConnectorVault

    secret = _SECRETS.get(channel_type)
    if secret is None:
        return ""
    try:
        saved = ConnectorVault(store).get(VAULT_PRINCIPAL, f"channel:{channel_type}") or {}
    except ValueError:
        # The vault key is missing or cannot decrypt it. The channel is then
        # without a token, which every caller already reports by name.
        return ""
    return saved.get(secret.name, "").strip()


def is_stored(store: SQLiteStore, channel_type: str) -> bool:
    """A token row exists. Read from metadata, so nothing is decrypted to ask."""
    from raiker.runtime.connector_ecosystem import ConnectorVault

    return ConnectorVault(store).metadata(VAULT_PRINCIPAL, f"channel:{channel_type}") is not None


def token(store: SQLiteStore | None, channel_type: str) -> str:
    """The token to use now, or empty. Never logged and never returned by the API."""
    secret = _SECRETS.get(channel_type)
    if secret is None:
        return ""
    from_env = os.environ.get(secret.name, "").strip()
    if from_env or store is None:
        return from_env
    return _stored(store, channel_type)


def source(store: SQLiteStore, channel_type: str) -> SecretSource | None:
    """Where the token in use comes from, or ``None`` when there is none."""
    secret = _SECRETS.get(channel_type)
    if secret is None:
        return None
    if os.environ.get(secret.name, "").strip():
        return "environment"
    return "raiker" if _stored(store, channel_type) else None


def save(store: SQLiteStore, channel_type: str, name: str, value: str) -> str | None:
    """Keep a pasted token in the vault. A refusal reason, or ``None``."""
    from raiker.runtime.connector_ecosystem import ConnectorVault

    secret = _SECRETS.get(channel_type)
    if secret is None or secret.name != name:
        return "channel_secret_unknown"
    value = value.strip()
    if not secret.shape.fullmatch(value):
        return "channel_secret_invalid"
    ConnectorVault(store).put(VAULT_PRINCIPAL, f"channel:{channel_type}", {name: value})
    return None


def remove(store: SQLiteStore, channel_type: str) -> bool:
    """Delete the stored token. True when there was one."""
    with store.connect() as connection:
        cursor = connection.execute(
            "DELETE FROM connector_credentials WHERE principal_id = ? AND connector_id = ?",
            (VAULT_PRINCIPAL, f"channel:{channel_type}"),
        )
    return cursor.rowcount > 0


def consented_hosts(store: SQLiteStore) -> frozenset[str]:
    """The provider hosts the owner opened by saving that provider's token here."""
    hosts = {
        secret.host
        for channel_type, secret in _SECRETS.items()
        if secret.host and is_stored(store, channel_type)
    }
    number = _stored(store, "signal")
    if number:
        hosts.add(f"127.0.0.1:{signal_port(number)}")
    return frozenset(hosts)
