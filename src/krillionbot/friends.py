"""Friends' typed answers, read from the owner's Krillion Friends page.

Not a published API, so this is best-effort like ``questions.py``: any failure means the nightly
question post falls back to emoji only. It needs the owner's saved Krillion sign-in
(KRILLION_SESSION, "<web key>|<refresh token>"), and Krillion only reveals friends' answers once the
owner has finished that day's dive. Never log the session, or a URL or exception text containing it.

``python -m krillionbot.friends`` checks the sign-in and lists who is visible, without any answers.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from datetime import date

import aiohttp

from .db import Store
from .dives import dive_number

log = logging.getLogger(__name__)

TOKEN_URL = "https://securetoken.googleapis.com/v1/token"
FRIENDS_URL = "https://krillion.io/api/friends"
MAX_ANSWERS = 12
MAX_LEN = 60

USERNAME = re.compile(r"[a-z0-9_.-]{2,32}")


class FriendsError(Exception):
    """Something we can describe safely: the message never contains the session."""


@dataclass(frozen=True, slots=True)
class FriendsDay:
    dive: int
    unlocked: bool  # False until the owner has finished that day's dive
    answers: dict[str, list[str | None]]  # krillion username -> one entry per prompt


def clean_username(raw: str) -> str | None:
    name = raw.strip().lstrip("@").lower()
    return name if USERNAME.fullmatch(name) else None


def parse_friends(payload: object) -> FriendsDay | None:
    """The feed's JSON, or None if it isn't the shape we expect. People not sharing are left out."""
    if not isinstance(payload, dict):
        return None
    board = payload.get("leaderboard")
    try:
        dive = dive_number(date.fromisoformat(payload.get("date")))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if not isinstance(board, list):
        return None
    found: dict[str, list[str | None]] = {}
    for row in board:
        if not isinstance(row, dict) or not isinstance(row.get("username"), str):
            continue
        rounds = row.get("answers")
        if not isinstance(rounds, list) or not 0 < len(rounds) <= MAX_ANSWERS:
            continue
        if not all(isinstance(r, dict) for r in rounds):
            continue
        texts = [r.get("answer") for r in rounds]
        found[row["username"].lower()] = [
            " ".join(t.split())[:MAX_LEN] or None if isinstance(t, str) else None for t in texts
        ]
    return FriendsDay(dive, payload.get("unlocked") is True, found)


async def fetch_friends(session: str) -> FriendsDay:
    key, sep, refresh = session.strip().partition("|")
    if not (key and sep and refresh):
        raise FriendsError("KRILLION_SESSION is not in the expected form")
    timeout = aiohttp.ClientTimeout(total=20)
    agent = {"User-Agent": "krillion-score-bot"}
    try:
        async with aiohttp.ClientSession(timeout=timeout, headers=agent) as http:
            async with http.post(
                TOKEN_URL,
                params={"key": key},
                data={"grant_type": "refresh_token", "refresh_token": refresh},
                headers={"Referer": "https://krillion.io/"},
            ) as resp:
                if resp.status != 200:
                    raise FriendsError(f"Krillion sign-in refused (HTTP {resp.status}); save it again")
                token = (await resp.json(content_type=None)).get("id_token")
            if not token:
                raise FriendsError("Krillion sign-in gave no token")
            async with http.get(FRIENDS_URL, headers={"Authorization": f"Bearer {token}"}) as resp:
                if resp.status != 200:
                    raise FriendsError(f"Friends page refused (HTTP {resp.status})")
                day = parse_friends(await resp.json(content_type=None))
    except FriendsError:
        raise
    except Exception as e:  # noqa: BLE001 — the text could include the URL and key, so keep only the type
        raise FriendsError(f"could not reach Krillion ({type(e).__name__})") from None
    if day is None:
        raise FriendsError("Friends page has changed shape")
    return day


async def remember_answers(store: Store, session: str) -> None:
    """Store what friends have answered so far today. Never raises."""
    if not session:
        return
    try:
        day = await fetch_friends(session)
        if not day.unlocked:
            log.warning("friends' answers for dive #%d are locked: the owner hasn't finished it", day.dive)
        for username, answers in day.answers.items():
            await store.save_answers(day.dive, username, answers)
        log.info("stored answers from %d people for dive #%d", len(day.answers), day.dive)
    except FriendsError as e:
        log.warning("no friends' answers: %s", e)
    except Exception:  # noqa: BLE001
        log.exception("storing friends' answers failed")


async def _check() -> None:
    from .config import load_settings

    session = load_settings().krillion_session
    if not session:
        print("KRILLION_SESSION is not set.")
        return
    try:
        day = await fetch_friends(session)
    except FriendsError as e:
        print(f"Not working: {e}")
        return
    print(f"Signed in. Dive #{day.dive}.")
    if not day.unlocked:
        print("Locked: finish today's dive on krillion.io first.")
    print(f"Answers visible from {len(day.answers)}: " + (", ".join(sorted(day.answers)) or "nobody yet"))


if __name__ == "__main__":
    asyncio.run(_check())
