"""SQLite persistence for the These Are Dark Times Discord bot.

Standard-library ``sqlite3`` only — no extra dependencies, and the file
survives restarts, so links, giveaways and bank requests are kept.

Tables:
  links            — Discord user <-> Torn name links (manual verification)
  giveaways        — giveaway runs (prize, end time, status, winners)
  giveaway_entries — one row per entrant per giveaway
  bank_requests    — bank requests and their outcomes
"""

import json
import os
import sqlite3
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS links (
    discord_id   TEXT PRIMARY KEY,
    torn_name    TEXT NOT NULL UNIQUE,
    status       TEXT NOT NULL DEFAULT 'pending',  -- pending | verified
    message_id   TEXT,                             -- verification post id
    created_at   INTEGER NOT NULL,
    verified_at  INTEGER,
    verified_by  TEXT,
    prev_nick    TEXT                              -- nickname before verification
);

CREATE TABLE IF NOT EXISTS giveaways (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    prize       TEXT NOT NULL,
    ends_at     INTEGER NOT NULL,
    max_winners INTEGER NOT NULL DEFAULT 1,
    channel_id  TEXT NOT NULL,
    message_id  TEXT,
    status      TEXT NOT NULL DEFAULT 'running',   -- running | ended | cancelled
    winner_ids  TEXT NOT NULL DEFAULT '[]',        -- JSON list of discord ids
    created_by  TEXT NOT NULL,
    created_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS giveaway_entries (
    giveaway_id INTEGER NOT NULL,
    discord_id  TEXT NOT NULL,
    entered_at  INTEGER NOT NULL,
    PRIMARY KEY (giveaway_id, discord_id),
    FOREIGN KEY (giveaway_id) REFERENCES giveaways (id)
);

CREATE TABLE IF NOT EXISTS bank_requests (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    requester_id TEXT NOT NULL,
    amount      INTEGER NOT NULL,
    reason      TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending',   -- pending | approved | denied
    decided_by  TEXT,
    decided_at  INTEGER,
    channel_id  TEXT NOT NULL,
    message_id  TEXT,
    created_at  INTEGER NOT NULL
);
"""


def now_ts() -> int:
    return int(time.time())


def connect(path: str) -> sqlite3.Connection:
    """Open (and create, if needed) the database, applying the schema."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    # Lightweight migration: databases created before the nickname-sync
    # update lack the prev_nick column. Harmless if it already exists.
    try:
        conn.execute("ALTER TABLE links ADD COLUMN prev_nick TEXT")
    except sqlite3.OperationalError:
        pass  # column already exists
    conn.execute("PRAGMA foreign_keys = ON")
    conn.commit()
    return conn


# --------------------------------------------------------------------------
# Links (verification)
# --------------------------------------------------------------------------

def get_link(conn, discord_id: str):
    return conn.execute(
        "SELECT * FROM links WHERE discord_id = ?", (str(discord_id),)
    ).fetchone()


def get_link_by_torn_name(conn, torn_name: str):
    return conn.execute(
        "SELECT * FROM links WHERE lower(torn_name) = lower(?)", (torn_name,)
    ).fetchone()


def get_link_by_message(conn, message_id: str):
    return conn.execute(
        "SELECT * FROM links WHERE message_id = ?", (str(message_id),)
    ).fetchone()


def create_link(conn, discord_id: str, torn_name: str, message_id=None):
    conn.execute(
        "INSERT INTO links (discord_id, torn_name, status, message_id, created_at)"
        " VALUES (?, ?, 'pending', ?, ?)",
        (str(discord_id), torn_name, str(message_id) if message_id else None, now_ts()),
    )
    conn.commit()


def set_link_message(conn, discord_id: str, message_id: str):
    conn.execute(
        "UPDATE links SET message_id = ? WHERE discord_id = ?",
        (str(message_id), str(discord_id)),
    )
    conn.commit()


def verify_link(conn, discord_id: str, verified_by: str):
    conn.execute(
        "UPDATE links SET status = 'verified', verified_at = ?, verified_by = ?"
        " WHERE discord_id = ?",
        (now_ts(), str(verified_by), str(discord_id)),
    )
    conn.commit()


def set_link_prev_nick(conn, discord_id: str, prev_nick):
    """Remember the nickname a member had before verification, so /unlink
    can restore it. prev_nick is None when they had no custom nickname."""
    conn.execute(
        "UPDATE links SET prev_nick = ? WHERE discord_id = ?",
        (prev_nick, str(discord_id)),
    )
    conn.commit()


def delete_link(conn, discord_id: str):
    conn.execute("DELETE FROM links WHERE discord_id = ?", (str(discord_id),))
    conn.commit()


def is_verified(conn, discord_id: str) -> bool:
    row = get_link(conn, str(discord_id))
    return bool(row and row["status"] == "verified")


# --------------------------------------------------------------------------
# Giveaways
# --------------------------------------------------------------------------

def create_giveaway(conn, prize: str, ends_at: int, max_winners: int,
                    channel_id: str, created_by: str) -> int:
    cur = conn.execute(
        "INSERT INTO giveaways (prize, ends_at, max_winners, channel_id,"
        " created_by, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (prize, ends_at, max_winners, str(channel_id), str(created_by), now_ts()),
    )
    conn.commit()
    return cur.lastrowid


def set_giveaway_message(conn, giveaway_id: int, message_id: str):
    conn.execute(
        "UPDATE giveaways SET message_id = ? WHERE id = ?",
        (str(message_id), giveaway_id),
    )
    conn.commit()


def get_giveaway(conn, giveaway_id: int):
    return conn.execute(
        "SELECT * FROM giveaways WHERE id = ?", (giveaway_id,)
    ).fetchone()


def get_giveaway_by_message(conn, message_id: str):
    return conn.execute(
        "SELECT * FROM giveaways WHERE message_id = ?", (str(message_id),)
    ).fetchone()


def get_running_giveaways(conn):
    return conn.execute(
        "SELECT * FROM giveaways WHERE status = 'running' ORDER BY ends_at"
    ).fetchall()


def get_recent_giveaways(conn, limit: int = 10):
    return conn.execute(
        "SELECT * FROM giveaways WHERE status != 'running'"
        " ORDER BY created_at DESC LIMIT ?",
        (limit,),
    ).fetchall()


def add_entry(conn, giveaway_id: int, discord_id: str) -> bool:
    """Add an entrant. Returns False if they already entered."""
    try:
        conn.execute(
            "INSERT INTO giveaway_entries (giveaway_id, discord_id, entered_at)"
            " VALUES (?, ?, ?)",
            (giveaway_id, str(discord_id), now_ts()),
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False


def get_entries(conn, giveaway_id: int):
    return conn.execute(
        "SELECT discord_id FROM giveaway_entries WHERE giveaway_id = ?",
        (giveaway_id,),
    ).fetchall()


def count_entries(conn, giveaway_id: int) -> int:
    row = conn.execute(
        "SELECT COUNT(*) AS n FROM giveaway_entries WHERE giveaway_id = ?",
        (giveaway_id,),
    ).fetchone()
    return row["n"]


def finish_giveaway(conn, giveaway_id: int, status: str, winner_ids):
    conn.execute(
        "UPDATE giveaways SET status = ?, winner_ids = ? WHERE id = ?",
        (status, json.dumps([str(w) for w in winner_ids]), giveaway_id),
    )
    conn.commit()


# --------------------------------------------------------------------------
# Bank requests
# --------------------------------------------------------------------------

def create_bank_request(conn, requester_id: str, amount: int, reason: str,
                        channel_id: str) -> int:
    cur = conn.execute(
        "INSERT INTO bank_requests (requester_id, amount, reason, channel_id,"
        " created_at) VALUES (?, ?, ?, ?, ?)",
        (str(requester_id), amount, reason, str(channel_id), now_ts()),
    )
    conn.commit()
    return cur.lastrowid


def set_bank_request_message(conn, request_id: int, message_id: str):
    conn.execute(
        "UPDATE bank_requests SET message_id = ? WHERE id = ?",
        (str(message_id), request_id),
    )
    conn.commit()


def get_bank_request_by_message(conn, message_id: str):
    return conn.execute(
        "SELECT * FROM bank_requests WHERE message_id = ?", (str(message_id),)
    ).fetchone()


def decide_bank_request(conn, request_id: int, status: str, decided_by: str):
    conn.execute(
        "UPDATE bank_requests SET status = ?, decided_by = ?, decided_at = ?"
        " WHERE id = ?",
        (status, str(decided_by), now_ts(), request_id),
    )
    conn.commit()


def get_bank_history(conn, discord_id=None, limit: int = 10):
    if discord_id:
        return conn.execute(
            "SELECT * FROM bank_requests WHERE requester_id = ?"
            " ORDER BY created_at DESC LIMIT ?",
            (str(discord_id), limit),
        ).fetchall()
    return conn.execute(
        "SELECT * FROM bank_requests ORDER BY created_at DESC LIMIT ?",
        (limit,),
    ).fetchall()


def total_approved_for(conn, discord_id: str) -> int:
    row = conn.execute(
        "SELECT COALESCE(SUM(amount), 0) AS total FROM bank_requests"
        " WHERE requester_id = ? AND status = 'approved'",
        (str(discord_id),),
    ).fetchone()
    return row["total"]
