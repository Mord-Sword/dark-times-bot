"""Configuration for the These Are Dark Times Discord bot.

All settings come from environment variables (a ``.env`` file works too).
No secrets are hardcoded here. Copy ``.env.example`` to ``.env`` and fill
in your values.

Nothing in this bot talks to the Torn API. Verification is manual:
members state their Torn name and a leader confirms it.
"""

import os

from dotenv import load_dotenv

load_dotenv()


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _env_int(name: str, default: int = 0) -> int:
    raw = os.environ.get(name, "")
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


# --- Required -------------------------------------------------------------
DISCORD_TOKEN = _env("DISCORD_TOKEN")

# --- Server ---------------------------------------------------------------
# Your Discord server (guild) ID. If set, slash commands sync to that
# server instantly. If left blank, commands sync globally instead, which
# can take up to an hour to appear. Find it by right-clicking your server
# in Discord (Developer Mode on) -> Copy Server ID.
GUILD_ID = _env_int("GUILD_ID", 0) or None

# --- Roles (matched by name; create them in your server) ------------------
VERIFIED_ROLE_NAME = _env("VERIFIED_ROLE_NAME", "Verified")
LEADER_ROLE_NAME = _env("LEADER_ROLE_NAME", "Leader")
OFFICER_ROLE_NAME = _env("OFFICER_ROLE_NAME", "Officer")
# Role to ping when a bank request comes in (usually Leader or Officer).
BANK_PING_ROLE_NAME = _env("BANK_PING_ROLE_NAME", "Leader")

# --- Channels (matched by name; create them in your server) ---------------
VERIFICATION_CHANNEL_NAME = _env("VERIFICATION_CHANNEL_NAME", "verification")
GIVEAWAYS_CHANNEL_NAME = _env("GIVEAWAYS_CHANNEL_NAME", "giveaways")
BANK_CHANNEL_NAME = _env("BANK_CHANNEL_NAME", "bank-requests")

# --- Storage --------------------------------------------------------------
DATABASE_PATH = _env("DATABASE_PATH", "data/bot.db")
