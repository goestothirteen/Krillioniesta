"""SQLite store. One row per person per dive; everything else is derived."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import UTC, datetime

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS chats (
    chat_id     INTEGER PRIMARY KEY,
    title       TEXT,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS players (
    chat_id     INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    name        TEXT NOT NULL,
    username    TEXT,
    PRIMARY KEY (chat_id, user_id)
);
CREATE TABLE IF NOT EXISTS results (
    chat_id     INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    dive        INTEGER NOT NULL,
    score       INTEGER NOT NULL,
    tiers       TEXT NOT NULL,
    posted_at   TEXT NOT NULL,
    PRIMARY KEY (chat_id, user_id, dive)
);
CREATE INDEX IF NOT EXISTS results_chat_dive ON results (chat_id, dive);
CREATE TABLE IF NOT EXISTS forfeits (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id     INTEGER NOT NULL,
    text        TEXT NOT NULL,
    added_by    INTEGER,
    used_week   TEXT
);
CREATE TABLE IF NOT EXISTS forfeit_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id     INTEGER NOT NULL,
    week        TEXT NOT NULL,   -- the week's monday
    user_id     INTEGER NOT NULL,
    text        TEXT NOT NULL,
    done_at     TEXT,
    UNIQUE (chat_id, week, user_id)
);
CREATE TABLE IF NOT EXISTS prompts (
    dive        INTEGER NOT NULL,
    idx         INTEGER NOT NULL,
    text        TEXT NOT NULL,
    PRIMARY KEY (dive, idx)
);
CREATE TABLE IF NOT EXISTS krillion_links (
    user_id     INTEGER PRIMARY KEY,   -- the same person in every chat
    username    TEXT NOT NULL UNIQUE   -- krillion.io username, lower case
);
CREATE TABLE IF NOT EXISTS answers (
    dive        INTEGER NOT NULL,
    username    TEXT NOT NULL,
    idx         INTEGER NOT NULL,
    text        TEXT,                  -- NULL when they left it blank
    PRIMARY KEY (dive, username, idx)
);
CREATE TABLE IF NOT EXISTS board_msgs (
    chat_id     INTEGER PRIMARY KEY,
    message_id  INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS posted (
    chat_id     INTEGER NOT NULL,
    kind        TEXT NOT NULL,   -- 'daily' | 'weekly' | 'nudge'
    key         TEXT NOT NULL,   -- dive number or week monday
    PRIMARY KEY (chat_id, kind, key)
);
"""


@dataclass(frozen=True, slots=True)
class Player:
    user_id: int
    name: str
    username: str | None = None


@dataclass(frozen=True, slots=True)
class Result:
    user_id: int
    dive: int
    score: int
    tiers: str
    posted_at: datetime


@dataclass(frozen=True, slots=True)
class Owed:
    """A forfeit handed to someone for a week."""

    id: int
    week: str
    user_id: int
    text: str
    done: bool


def _now() -> str:
    return datetime.now(tz=UTC).isoformat()


def _dt(s: str) -> datetime:
    return datetime.fromisoformat(s)


class Store:
    def __init__(self, path: str) -> None:
        self.path = path
        self._db: aiosqlite.Connection | None = None

    async def open(self) -> None:
        if self.path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        self._db = await aiosqlite.connect(self.path)
        self._db.row_factory = aiosqlite.Row
        await self._db.execute("PRAGMA journal_mode=WAL")
        await self._db.execute("PRAGMA foreign_keys=ON")
        await self._db.executescript(SCHEMA)
        await self._db.commit()

    async def close(self) -> None:
        if self._db:
            await self._db.close()
            self._db = None

    @property
    def db(self) -> aiosqlite.Connection:
        assert self._db is not None, "Store not opened"
        return self._db

    # -- chats & players -------------------------------------------------

    async def ensure_chat(self, chat_id: int, title: str | None) -> None:
        await self.db.execute(
            "INSERT INTO chats (chat_id, title, created_at) VALUES (?, ?, ?) "
            "ON CONFLICT(chat_id) DO UPDATE SET title=excluded.title",
            (chat_id, title, _now()),
        )
        await self.db.commit()

    async def chat_ids(self) -> list[int]:
        cur = await self.db.execute("SELECT chat_id FROM chats")
        return [r[0] for r in await cur.fetchall()]

    async def forget_chat(self, chat_id: int) -> None:
        await self.db.execute("DELETE FROM chats WHERE chat_id=?", (chat_id,))
        await self.db.commit()

    async def upsert_player(self, chat_id: int, player: Player) -> None:
        await self.db.execute(
            "INSERT INTO players (chat_id, user_id, name, username) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(chat_id, user_id) DO UPDATE SET name=excluded.name, username=excluded.username",
            (chat_id, player.user_id, player.name, player.username),
        )
        await self.db.commit()

    async def players(self, chat_id: int) -> dict[int, Player]:
        cur = await self.db.execute(
            "SELECT user_id, name, username FROM players WHERE chat_id=?", (chat_id,)
        )
        return {r["user_id"]: Player(r["user_id"], r["name"], r["username"]) for r in await cur.fetchall()}

    # -- results -----------------------------------------------------------

    async def add_result(self, chat_id: int, user_id: int, dive: int, score: int, tiers: str) -> bool:
        """Store a result. Returns False if this person already has one for the dive."""
        cur = await self.db.execute(
            "INSERT OR IGNORE INTO results (chat_id, user_id, dive, score, tiers, posted_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (chat_id, user_id, dive, score, tiers, _now()),
        )
        await self.db.commit()
        return cur.rowcount == 1

    async def get_result(self, chat_id: int, user_id: int, dive: int) -> Result | None:
        cur = await self.db.execute(
            "SELECT user_id, dive, score, tiers, posted_at FROM results "
            "WHERE chat_id=? AND user_id=? AND dive=?",
            (chat_id, user_id, dive),
        )
        row = await cur.fetchone()
        return self._result(row) if row else None

    async def results_for_dive(self, chat_id: int, dive: int) -> list[Result]:
        cur = await self.db.execute(
            "SELECT user_id, dive, score, tiers, posted_at FROM results WHERE chat_id=? AND dive=? "
            "ORDER BY score DESC, posted_at ASC",
            (chat_id, dive),
        )
        return [self._result(r) for r in await cur.fetchall()]

    async def results_for_dives(self, chat_id: int, dives: list[int]) -> list[Result]:
        if not dives:
            return []
        marks = ",".join("?" * len(dives))
        cur = await self.db.execute(
            f"SELECT user_id, dive, score, tiers, posted_at FROM results "
            f"WHERE chat_id=? AND dive IN ({marks}) ORDER BY dive, score DESC, posted_at ASC",
            (chat_id, *dives),
        )
        return [self._result(r) for r in await cur.fetchall()]

    async def all_results(self, chat_id: int) -> list[Result]:
        cur = await self.db.execute(
            "SELECT user_id, dive, score, tiers, posted_at FROM results WHERE chat_id=? ORDER BY dive",
            (chat_id,),
        )
        return [self._result(r) for r in await cur.fetchall()]

    async def user_results(self, chat_id: int, user_id: int) -> list[Result]:
        cur = await self.db.execute(
            "SELECT user_id, dive, score, tiers, posted_at FROM results "
            "WHERE chat_id=? AND user_id=? ORDER BY dive",
            (chat_id, user_id),
        )
        return [self._result(r) for r in await cur.fetchall()]

    async def latest_result(self, chat_id: int, user_id: int) -> Result | None:
        """The result this person posted most recently (by time, not dive number)."""
        cur = await self.db.execute(
            "SELECT user_id, dive, score, tiers, posted_at FROM results "
            "WHERE chat_id=? AND user_id=? ORDER BY posted_at DESC LIMIT 1",
            (chat_id, user_id),
        )
        row = await cur.fetchone()
        return self._result(row) if row else None

    async def delete_result(self, chat_id: int, user_id: int, dive: int) -> bool:
        cur = await self.db.execute(
            "DELETE FROM results WHERE chat_id=? AND user_id=? AND dive=?", (chat_id, user_id, dive)
        )
        await self.db.commit()
        return cur.rowcount == 1

    async def clear_dive(self, chat_id: int, dive: int) -> int:
        """Wipe everyone's results for one dive (and let its wrap post again)."""
        cur = await self.db.execute("DELETE FROM results WHERE chat_id=? AND dive=?", (chat_id, dive))
        await self.db.execute(
            "DELETE FROM posted WHERE chat_id=? AND kind IN ('daily','nudge') AND key=?", (chat_id, str(dive))
        )
        await self.db.commit()
        return cur.rowcount

    async def clear_chat(self, chat_id: int) -> int:
        """Wipe every result, forfeit and post marker for a chat. Players are kept."""
        cur = await self.db.execute("DELETE FROM results WHERE chat_id=?", (chat_id,))
        await self.db.execute("DELETE FROM forfeits WHERE chat_id=?", (chat_id,))
        await self.db.execute("DELETE FROM forfeit_log WHERE chat_id=?", (chat_id,))
        await self.db.execute("DELETE FROM posted WHERE chat_id=?", (chat_id,))
        await self.db.commit()
        return cur.rowcount

    @staticmethod
    def _result(r: aiosqlite.Row) -> Result:
        return Result(r["user_id"], r["dive"], r["score"], r["tiers"], _dt(r["posted_at"]))

    # -- forfeits ----------------------------------------------------------

    async def add_forfeit(self, chat_id: int, text: str, added_by: int | None) -> None:
        await self.db.execute(
            "INSERT INTO forfeits (chat_id, text, added_by) VALUES (?, ?, ?)", (chat_id, text, added_by)
        )
        await self.db.commit()

    async def forfeits(self, chat_id: int) -> list[tuple[int, str, str | None]]:
        cur = await self.db.execute(
            "SELECT id, text, used_week FROM forfeits WHERE chat_id=? ORDER BY id", (chat_id,)
        )
        return [(r["id"], r["text"], r["used_week"]) for r in await cur.fetchall()]

    async def remove_forfeit(self, chat_id: int, forfeit_id: int) -> bool:
        cur = await self.db.execute(
            "DELETE FROM forfeits WHERE chat_id=? AND id=?", (chat_id, forfeit_id)
        )
        await self.db.commit()
        return cur.rowcount == 1

    async def draw_forfeit(self, chat_id: int, week_key: str) -> str | None:
        """Pick a random unused forfeit and mark it used for this week."""
        cur = await self.db.execute(
            "SELECT id, text FROM forfeits WHERE chat_id=? AND used_week IS NULL ORDER BY RANDOM() LIMIT 1",
            (chat_id,),
        )
        row = await cur.fetchone()
        if row is None:
            # All used up — recycle.
            await self.db.execute("UPDATE forfeits SET used_week=NULL WHERE chat_id=?", (chat_id,))
            cur = await self.db.execute(
                "SELECT id, text FROM forfeits WHERE chat_id=? ORDER BY RANDOM() LIMIT 1", (chat_id,)
            )
            row = await cur.fetchone()
            if row is None:
                return None
        await self.db.execute("UPDATE forfeits SET used_week=? WHERE id=?", (week_key, row["id"]))
        await self.db.commit()
        return row["text"]

    # -- who got which forfeit ------------------------------------------------

    async def assign_forfeit(self, chat_id: int, week: str, user_ids: list[int], text: str) -> None:
        """Record the week's forfeit against everyone who finished last (ties share it)."""
        await self.db.executemany(
            "INSERT OR IGNORE INTO forfeit_log (chat_id, week, user_id, text) VALUES (?, ?, ?, ?)",
            [(chat_id, week, u, text) for u in user_ids],
        )
        await self.db.commit()

    async def week_forfeits(self, chat_id: int, week: str) -> list[Owed]:
        cur = await self.db.execute(
            "SELECT id, week, user_id, text, done_at FROM forfeit_log WHERE chat_id=? AND week=? ORDER BY id",
            (chat_id, week),
        )
        return [self._owed(r) for r in await cur.fetchall()]

    async def owed_forfeits(self, chat_id: int) -> list[Owed]:
        """Forfeits nobody has ticked off yet, oldest first."""
        cur = await self.db.execute(
            "SELECT id, week, user_id, text, done_at FROM forfeit_log "
            "WHERE chat_id=? AND done_at IS NULL ORDER BY week, id",
            (chat_id,),
        )
        return [self._owed(r) for r in await cur.fetchall()]

    async def mark_forfeit_done(self, chat_id: int, user_id: int) -> Owed | None:
        """Tick off this person's oldest outstanding forfeit. None if they owe nothing."""
        cur = await self.db.execute(
            "SELECT id, week, user_id, text, done_at FROM forfeit_log "
            "WHERE chat_id=? AND user_id=? AND done_at IS NULL ORDER BY week, id LIMIT 1",
            (chat_id, user_id),
        )
        row = await cur.fetchone()
        if row is None:
            return None
        await self.db.execute("UPDATE forfeit_log SET done_at=? WHERE id=?", (_now(), row["id"]))
        await self.db.commit()
        return Owed(row["id"], row["week"], row["user_id"], row["text"], True)

    @staticmethod
    def _owed(r: aiosqlite.Row) -> Owed:
        return Owed(r["id"], r["week"], r["user_id"], r["text"], r["done_at"] is not None)

    # -- the day's prompts (the same for every chat) ---------------------------

    async def save_prompts(self, dive: int, texts: list[str]) -> None:
        await self.db.executemany(
            "INSERT OR REPLACE INTO prompts (dive, idx, text) VALUES (?, ?, ?)",
            [(dive, i, t) for i, t in enumerate(texts)],
        )
        await self.db.commit()

    async def prompts(self, dive: int) -> list[str]:
        cur = await self.db.execute("SELECT text FROM prompts WHERE dive=? ORDER BY idx", (dive,))
        return [r["text"] for r in await cur.fetchall()]

    # -- krillion usernames and typed answers (shared by every chat) ---------------

    async def link_krillion(self, user_id: int, username: str) -> bool:
        """Tie a Telegram user to a Krillion username. False if someone else already has it."""
        cur = await self.db.execute("SELECT user_id FROM krillion_links WHERE username=?", (username,))
        row = await cur.fetchone()
        if row is not None and row["user_id"] != user_id:
            return False
        await self.db.execute(
            "INSERT INTO krillion_links (user_id, username) VALUES (?, ?) "
            "ON CONFLICT(user_id) DO UPDATE SET username=excluded.username",
            (user_id, username),
        )
        await self.db.commit()
        return True

    async def unlink_krillion(self, user_id: int) -> bool:
        cur = await self.db.execute("DELETE FROM krillion_links WHERE user_id=?", (user_id,))
        await self.db.commit()
        return cur.rowcount == 1

    async def krillion_username(self, user_id: int) -> str | None:
        cur = await self.db.execute("SELECT username FROM krillion_links WHERE user_id=?", (user_id,))
        row = await cur.fetchone()
        return row["username"] if row else None

    async def save_answers(self, dive: int, username: str, texts: list[str | None]) -> None:
        await self.db.executemany(
            "INSERT OR REPLACE INTO answers (dive, username, idx, text) VALUES (?, ?, ?, ?)",
            [(dive, username, i, t) for i, t in enumerate(texts)],
        )
        await self.db.commit()

    async def answers_seen(self, username: str) -> bool:
        """Whether we have ever received this person's answers, i.e. the friend step is done."""
        cur = await self.db.execute("SELECT 1 FROM answers WHERE username=? LIMIT 1", (username,))
        return await cur.fetchone() is not None

    async def answers(self, dive: int) -> dict[int, dict[int, str]]:
        """Linked Telegram user -> question index -> what they typed."""
        cur = await self.db.execute(
            "SELECT l.user_id, a.idx, a.text FROM answers a JOIN krillion_links l ON l.username = a.username "
            "WHERE a.dive=? AND a.text IS NOT NULL",
            (dive,),
        )
        out: dict[int, dict[int, str]] = {}
        for r in await cur.fetchall():
            out.setdefault(r["user_id"], {})[r["idx"]] = r["text"]
        return out

    async def links_without_answers(self, dive: int) -> dict[int, str]:
        """Linked people we got nothing from for this dive (user -> Krillion username).

        Empty when nobody's answers came in: then the fetch failed, and it isn't their fault.
        """
        cur = await self.db.execute(
            "SELECT user_id, username FROM krillion_links "
            "WHERE EXISTS (SELECT 1 FROM answers WHERE dive=?) "
            "AND username NOT IN (SELECT username FROM answers WHERE dive=?)",
            (dive, dive),
        )
        return {r["user_id"]: r["username"] for r in await cur.fetchall()}

    # -- the one live board card per chat ----------------------------------------

    async def swap_board_message(self, chat_id: int, message_id: int) -> int | None:
        """Remember the newest board card; return the previous card's id so it can be deleted."""
        cur = await self.db.execute("SELECT message_id FROM board_msgs WHERE chat_id=?", (chat_id,))
        row = await cur.fetchone()
        previous = row["message_id"] if row else None
        await self.db.execute(
            "INSERT INTO board_msgs (chat_id, message_id) VALUES (?, ?) "
            "ON CONFLICT(chat_id) DO UPDATE SET message_id=excluded.message_id",
            (chat_id, message_id),
        )
        await self.db.commit()
        return previous if previous != message_id else None

    # -- idempotent posting ------------------------------------------------

    async def mark_posted(self, chat_id: int, kind: str, key: str) -> bool:
        """Returns True the first time (chat, kind, key) is marked, False on repeats."""
        cur = await self.db.execute(
            "INSERT OR IGNORE INTO posted (chat_id, kind, key) VALUES (?, ?, ?)", (chat_id, kind, str(key))
        )
        await self.db.commit()
        return cur.rowcount == 1
