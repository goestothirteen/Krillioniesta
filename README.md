# Krillioniesta — Krillion scores for a Telegram group

Everyone plays the [Krillion](https://krillion.io) Daily dive, taps **Copy
result**, and pastes it in the group. The bot logs each paste and keeps the
daily, weekly (Mon–Sun) and all-time boards. The lowest combined score of the
week draws a forfeit from the jar.

```
Krillion #118 🦐
415

🦑🦑🦑🏮🦑🦑🐟
```

Krillion has no API, so the paste *is* the data. The emoji row is recomputed
against the score, so an edited paste is rejected. Unlimited results
(`Krillion ∞`) are rejected too. One paste per person per dive; first counts.

## What it does

- Replies to every valid paste with the score, today's standings so far and
  who still hasn't dived. Calls out personal bests, 🌟 gems, 🤡 Too Clevers.
- Posts the day's wrap 10 minutes before the next dive opens (midnight New
  York = 1pm Singapore in winter, 12pm in summer). Diver of the day, Plankton
  of the day.
- Sunday's wrap also closes the week: winner, lowest combined, and a forfeit
  drawn from the jar (`/forfeit add …`). Missed days count as 0; only people
  who dived at least once that week are ranked. The forfeit is recorded against
  whoever finished last (a tie shares it) and stays on the "still owed" list
  until they send `/forfeit done`.
- The Sunday post also names the Flop of the Week: the lowest single dive of
  the week (ties share it; missed days don't count). `/flops` and the Flops
  button show the 5 worst dives ever.
- `/alltime` and `/me` show each answer tier as a count and a share of all
  answers.
- Boards put each person's score on one line and their stats (or emoji strip)
  on the next, with a blank line between people.
- After the wrap it posts the dive question by question: each prompt with
  everyone's emoji. The prompts come from the feed krillion.io's own page uses
  (`questions.py`, best-effort, once or twice a day). Never shown for a dive
  that is still open. `/questions` shows the last closed dive.
- Typed answers: if the owner's Krillion sign-in is saved (below), that post also shows what people
  typed. Only for people who added the owner as a Krillion friend with answer sharing on, and who
  sent the bot `/link theirusername`. `/unlink` stops it. The owner has to finish the day's dive
  before the wrap, or Krillion keeps the answers locked and the post is emoji only.
- Evening nudge (21:00 SGT) tagging anyone active in the last 7 dives who
  hasn't posted today's.
- `/today` `/yesterday` `/week` `/week last` `/alltime` `/flops` `/me` `/forfeit` `/tiers` `/help`

Dive #1 was 16 July 2026, so the dive number maps to a date regardless of when
someone pastes — late entries land on the right day.

## Setup

1. @BotFather → `/newbot` → name "Krillioniesta Bot", pick a free handle. Copy the token.
2. @BotFather → `/setprivacy` → pick the bot → **Disable**. Without this the bot
   cannot see pastes in a group. (If the bot is already in a group, remove and
   re-add it after changing this.)
3. `cp .env.example .env` and put the token in.
4. `docker compose up -d --build`, then `docker compose logs -f`.
5. Add the bot to the group. It says hello; paste a result.

### Showing typed answers (optional)

The bot reads the owner's Krillion Friends page (`friends.py`, unofficial, best-effort).

1. On a computer, sign in at krillion.io, press F12, open **Console**, and run this. It copies your
   saved Krillion sign-in to the clipboard:

   ```js
   {const put=copy;indexedDB.open('firebaseLocalStorageDb').onsuccess=e=>{e.target.result.transaction('firebaseLocalStorage').objectStore('firebaseLocalStorage').getAll().onsuccess=r=>{const u=r.target.result.map(x=>x.value).find(v=>v?.stsTokenManager&&!v.isAnonymous);if(u){put(u.apiKey+'|'+u.stsTokenManager.refreshToken);console.log('Copied')}else console.log('Not signed in')}}}
   ```
2. Add it to `.env` on the server as `KRILLION_SESSION='…'`, and your friend-invite link as
   `KRILLION_INVITE='…'` so `/link` can show people how to connect. Treat it like a password: never commit
   it or paste it in a chat.
3. `docker compose up -d --build`, then `docker compose exec bot python -m krillionbot.friends`. It
   says whether the sign-in works and whose answers are visible, without showing any.

## Develop

```bash
uv sync --extra dev
uv run pytest -q
uv run ruff check src tests
```

## Layout

```
src/krillionbot/
  parser.py     share-text → (dive, score, tiers); validates the sum
  friends.py    typed answers from the owner's Krillion Friends page
  dives.py      dive number ↔ date, weeks, reset time (New York midnight)
  db.py         SQLite store (aiosqlite): chats, players, results, forfeits
  stats.py      pure leaderboard maths: daily rank, weekly totals, all-time, streaks
  views.py      HTML message formatting (no <pre>)
  handlers.py   aiogram handlers: pastes + commands + membership
  scheduler.py  nightly wrap, Sunday weekly wrap, evening nudge, startup catch-up
```
