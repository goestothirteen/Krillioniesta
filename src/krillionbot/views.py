"""Chat formatting. Proportional HTML text — never <pre> blocks (they look like code on phones)."""

from __future__ import annotations

from datetime import date, timedelta
from html import escape

from .db import Owed, Player, Result
from .dives import dive_date, fmt_date
from .parser import MAX_SCORE, TIER_ORDER, TIERS, ShareResult
from .stats import AllTime, Ranked, WeekRow, rank, week_losers

MAX_MESSAGE = 4096  # Telegram's limit for one message
MEDALS = {1: "🥇", 2: "🥈", 3: "🥉"}


def name_of(players: dict[int, Player], user_id: int) -> str:
    p = players.get(user_id)
    return escape(p.name) if p else f"player {user_id}"


def mention(players: dict[int, Player], user_id: int) -> str:
    p = players.get(user_id)
    label = escape(p.name) if p else f"player {user_id}"
    return f'<a href="tg://user?id={user_id}">{label}</a>'


def _place(r: Ranked) -> str:
    return MEDALS.get(r.rank, f"{r.rank}.")


def _n(n: int | float) -> str:
    return f"{n:,.0f}"


# -- paste acknowledgement ------------------------------------------------


def ack_lines(name: str, res: ShareResult, prev_best: int | None) -> list[str]:
    """The flavour lines under a fresh paste."""
    lines: list[str] = []
    if res.score == MAX_SCORE:
        lines.append("💯 A PERFECT 700. Seven One-in-a-Krillions. Frame it.")
    elif res.gems:
        lines.append(f"🌟 {res.gems} One in a Krillion{'s' if res.gems > 1 else ''}!")
    if prev_best is not None and res.score > prev_best:
        lines.append(f"📈 New personal best (was {prev_best}).")
    if res.clowns:
        lines.append(f"🤡 {res.clowns} Too Clever — the clown wall grows.")
    if res.misses:
        lines.append(f"⬛ {res.misses} blank{'s' if res.misses > 1 else ''}.")
    if res.tiers.count("🫧") >= 4:
        lines.append("🫧 Plankton soup today.")
    return lines


def _and(names: list[str]) -> str:
    return " & ".join(names)


def _dive_lines(results: list[Result], ranked: list[Ranked], players: dict[int, Player]) -> list[str]:
    """Name and score, the emoji strip underneath, and a blank line between people."""
    by_user = {r.user_id: r for r in results}
    lines: list[str] = []
    for i, r in enumerate(ranked):
        if i:
            lines.append("")
        res = by_user[r.user_id]
        lines.append(f"{_place(r)} {name_of(players, r.user_id)}  <b>{res.score}</b>")
        lines.append(f"      {res.tiers}")
    return lines


def today_board(dive: int, results: list[Result], ranked: list[Ranked], players: dict[int, Player],
                waiting: list[int], live: bool) -> str:
    d = dive_date(dive)
    title = f"🦐 <b>Dive #{dive} · {fmt_date(d)}</b>"
    if live:
        title += " <i>(so far)</i>"
    lines = [title, ""]
    if not ranked:
        lines.append("<i>No dives logged yet.</i>")
    lines += _dive_lines(results, ranked, players)
    if waiting:
        lines.append("")
        lines.append("⏳ Still to dive: " + ", ".join(name_of(players, u) for u in waiting))
    return "\n".join(lines)


def daily_wrap(dive: int, results: list[Result], ranked: list[Ranked], players: dict[int, Player]) -> str:
    d = dive_date(dive)
    lines = [f"🌙 <b>Dive #{dive} wrap · {fmt_date(d)}</b>", ""]
    lines += _dive_lines(results, ranked, players)
    if len(ranked) >= 2:
        top = [r for r in ranked if r.rank == 1]
        bottom_score = ranked[-1].score
        bottom = [r for r in ranked if r.score == bottom_score]
        lines.append("")
        if len(top) == 1:
            lines.append(f"👑 Diver of the day: {name_of(players, top[0].user_id)}")
        else:
            lines.append("👑 Shared top spot: " + _and([name_of(players, t.user_id) for t in top]))
        if bottom_score != ranked[0].score:
            lines.append("🫧 Plankton of the day: " + _and([name_of(players, b.user_id) for b in bottom]))
    return "\n".join(lines)


def questions_board(dive: int, results: list[Result], ranked: list[Ranked], players: dict[int, Player],
                    prompts: list[str], answers: dict[int, dict[int, str]] | None = None,
                    missing: dict[int, str] | None = None) -> str:
    """Each prompt with everyone's emoji for it. Only ever shown for a dive that has closed.

    With typed ``answers`` (user -> question index -> text) everyone gets a line of their own.
    ``missing`` (user -> Krillion username) are linked people whose answers never arrived: they get a
    note by their name, once, on the first question.
    """
    answers = {r.user_id: answers[r.user_id] for r in ranked if r.user_id in answers} if answers else {}
    missing = {r.user_id: missing[r.user_id] for r in ranked if r.user_id in missing} if missing else {}
    lines = [f"❓ <b>Dive #{dive} · question by question</b>", f"<i>{fmt_date(dive_date(dive))}</i>"]
    if not ranked:
        lines += ["", "<i>Nobody dived that day.</i>"]
        return "\n".join(lines)
    by_user = {r.user_id: r for r in results}
    strips = {u: list(res.tiers) for u, res in by_user.items()}  # stored strips are one char per prompt
    count = max([len(prompts), *(len(s) for s in strips.values())])
    for i in range(count):
        lines.append("")
        label = escape(prompts[i]) if i < len(prompts) else "<i>(question not saved)</i>"
        lines.append(f"<b>{i + 1}.</b> {label}")
        here = [r.user_id for r in ranked if i < len(strips[r.user_id])]
        if answers or missing:
            for u in here:
                typed = answers.get(u, {}).get(i)
                said = f": {escape(typed)}" if typed else ""
                if i == 0 and u in missing:
                    said = (
                        f" <i>(no answers from @{escape(missing[u])}: have you added me on Krillion? "
                        "Is your Krillion ID correct? Send /link to check)</i>"
                    )
                lines.append(f"{strips[u][i]} {name_of(players, u)}{said}")
            continue
        picks = [f"{name_of(players, u)} {strips[u][i]}" for u in here]
        lines.append("      " + " · ".join(picks))
    return "\n".join(lines)


def split_message(text: str, limit: int = MAX_MESSAGE) -> list[str]:
    """Cut a long board into messages Telegram will accept: between blocks, or between lines if it must."""
    parts: list[str] = []
    current = ""
    for block in text.split("\n\n"):
        pieces = [block] if len(block) <= limit else block.split("\n")
        for n, piece in enumerate(pieces):
            glue = "\n" if n else "\n\n"
            if current and len(current) + len(glue) + len(piece) > limit:
                parts.append(current)
                current = piece
            else:
                current = current + glue + piece if current else piece
    return [*parts, current]


# -- weekly ------------------------------------------------------------------


def weekly_board(monday: date, rows: list[WeekRow], players: dict[int, Player], dives_done: int,
                 final: bool, owed: list[Owed] | None = None, announce: bool = False,
                 flops: list[Result] | None = None) -> str:
    """``owed`` is the forfeit recorded for this week (one entry per person who finished last).

    ``announce`` is the Sunday post itself: only then do we complain about an empty jar.
    ``flops`` is the week's lowest single dive (ties share it); shown once the week is final.
    """
    sunday = monday + timedelta(days=6)
    head = f"📅 <b>Week {fmt_date(monday)} – {fmt_date(sunday)}</b>"
    if not final:
        head += f" <i>({dives_done} of 7 dives in)</i>"
    lines = [head, ""]
    if not rows:
        lines.append("<i>Nobody has dived this week yet.</i>")
        return "\n".join(lines)
    ranked = {r.user_id: r for r in rank([(w.user_id, w.total) for w in rows])}
    for i, w in enumerate(rows):
        if i:
            lines.append("")  # breathing room between people
        lines.append(f"{_place(ranked[w.user_id])} {name_of(players, w.user_id)}  <b>{_n(w.total)}</b>")
        lines.append(f"      <i>{w.played}/7 dives · avg {_n(w.average)} · best {w.best}</i>")

    owed = owed or []
    losers = [o.user_id for o in owed] or week_losers(rows)
    if len(rows) >= 2:
        lines.append("")
        if final:
            winners = [w.user_id for w in rows if w.total == rows[0].total]
            lines.append("🏆 Week winner: " + _and([name_of(players, u) for u in winners]))
            if losers:
                lines.append("💀 Lowest combined: " + _and([mention(players, u) for u in losers]))
            else:
                lines.append("🤝 Dead level at the bottom — nobody takes the forfeit.")
            if owed:
                left = [o.user_id for o in owed if not o.done]
                if not left:
                    status = " ✅ done"
                elif len(owed) > 1:
                    status = " ⏳ still owed by " + _and([name_of(players, u) for u in left])
                else:
                    status = " ⏳ still owed"
                lines.append(f"🎲 Forfeit: <b>{escape(owed[0].text)}</b>{status}")
            elif announce and losers:
                lines.append("🎲 No forfeits in the jar — add some with /forfeit add …")
        elif losers:
            lines.append("💀 Forfeit zone: " + _and([name_of(players, u) for u in losers]))
    if final and flops:
        lines.append("")
        lines.append("🤦 <b>Flop of the week</b>")
        for f in flops:
            lines.append(f"{name_of(players, f.user_id)}  <b>{f.score}</b>  "
                         f"<i>dive #{f.dive} · {fmt_date(dive_date(f.dive))}</i>")
            lines.append(f"      {f.tiers}")
    return "\n".join(lines)


def flops_board(worst: list[Result], players: dict[int, Player]) -> str:
    """Hall of shame: the lowest single dives ever logged in this chat."""
    lines = [f"🤦 <b>Hall of Shame · {len(worst) or 5} worst dives ever</b>", ""]
    if not worst:
        lines.append("<i>Nothing logged yet. Nobody has embarrassed themselves. Yet.</i>")
        return "\n".join(lines)
    for i, r in enumerate(worst, start=1):
        if i > 1:
            lines.append("")
        lines.append(f"{i}. {name_of(players, r.user_id)}  <b>{r.score}</b>")
        lines.append(f"      {r.tiers}")
        lines.append(f"      <i>dive #{r.dive} · {fmt_date(dive_date(r.dive))}</i>")
    return "\n".join(lines)


# -- all time ------------------------------------------------------------------


def alltime_board(rows: list[AllTime], players: dict[int, Player], total_dives_logged: int) -> str:
    lines = [f"🏆 <b>All-time · average per dive</b> <i>({total_dives_logged} dives logged)</i>", ""]
    if not rows:
        lines.append("<i>Nothing logged yet. Paste a Krillion result to start.</i>")
        return "\n".join(lines)
    for i, a in enumerate(rows, start=1):
        if i > 1:
            lines.append("")
        place = MEDALS.get(i, f"{i}.")
        bits = [f"{a.dives} dives", f"total {_n(a.total)}", f"best {a.best}"]
        if a.wins:
            bits.append(f"👑{a.wins}")
        if a.current_streak >= 2:
            bits.append(f"🔥{a.current_streak}")
        lines.append(f"{place} {name_of(players, a.user_id)}  <b>{_n(a.average)}</b>")
        lines.append(f"      <i>{' · '.join(bits)}</i>")
        lines += [f"      {row}" for row in _tier_tally(a)]
    lines.append("")
    lines.append("<i>👑 daily wins · 🔥 current streak · emoji rows = how many of each answer, "
                 "and its share of all answers</i>")
    return "\n".join(lines)


TALLY_PER_ROW = 4  # count + percent for all seven tiers is too wide for one phone line


def _tier_tally(a: AllTime) -> list[str]:
    """Count and share of each answer, best tier first. Zeros stay in so every row lines up."""
    answers = sum(a.tiers.values())
    cells = []
    for g in TIER_ORDER:
        n = a.tiers.get(g, 0)
        pct = round(100 * n / answers) if answers else 0
        cells.append(f"{g} {n} ({pct}%)")
    return ["   ".join(cells[i:i + TALLY_PER_ROW]) for i in range(0, len(cells), TALLY_PER_ROW)]


def me_card(a: AllTime | None, name: str, recent: list[Result]) -> str:
    if a is None or a.dives == 0:
        return f"<b>{escape(name)}</b> — no dives logged yet. Paste your Krillion result here."
    lines = [
        f"🤿 <b>{escape(name)}</b>",
        f"Average <b>{_n(a.average)}</b> over {a.dives} dives · total {_n(a.total)}",
        f"Best {a.best} (dive #{a.best_dive}) · worst {a.worst}",
        f"👑 {a.wins} daily wins",
        f"🔥 Streak {a.current_streak} (longest {a.longest_streak})",
        "",
        "Answers:",
        *_tier_tally(a),
    ]
    if recent:
        lines.append("")
        lines.append("Last dives: " + "  ".join(f"#{r.dive} {r.score}" for r in recent[-5:]))
    return "\n".join(lines)


def forfeit_list(items: list[tuple[int, str, str | None]], owed: list[Owed] | None = None,
                 players: dict[int, Player] | None = None) -> str:
    lines: list[str] = []
    if items:
        lines.append("🎲 <b>Forfeit jar</b>")
        for fid, text, used in items:
            flag = " <i>(used)</i>" if used else ""
            lines.append(f"{fid}. {escape(text)}{flag}")
    else:
        lines.append("🎲 The forfeit jar is empty. Add one with:\n/forfeit add Buy everyone bubble tea")
    if owed:
        lines.append("")
        lines.append("⏳ <b>Still owed</b>")
        for o in owed:
            week = fmt_date(date.fromisoformat(o.week))
            lines.append(f"{name_of(players or {}, o.user_id)} — {escape(o.text)} <i>(week of {week})</i>")
    lines.append("")
    lines.append("<i>/forfeit add … · /forfeit remove N · /forfeit done once you've paid up</i>")
    return "\n".join(lines)


LINK_STATUS = {
    "ok": "✅ You're linked as <b>@{u}</b> and I can see your answers. All set!",
    "waiting": "✅ You're linked as <b>@{u}</b> and connected on Krillion. "
               "Finish today's dive and your answers will show.",
    "private": "🔒 I found <b>@{u}</b> on Krillion, but not your answers. Turn on "
               "“Share my answers with friends” on your Krillion Friends page, then send /link again.",
    "absent": "❌ I can't find <b>@{u}</b> among the owner's Krillion friends. Do step 1 below, or if that's "
              "the wrong Krillion ID, send /link with the right one. Then send /link again to check.",
    "unknown": "🔗 You're linked as <b>@{u}</b>. I can't check Krillion right now, "
               "so make sure you've done step 1 too.",
}


def link_steps(username: str | None, status: str, invite: str) -> str:
    """Where this person stands, then always the two steps, so the rest of the group can follow them."""
    where = f'<a href="{escape(invite)}">Tap here to add</a>' if invite else "Add"
    top = LINK_STATUS[status].format(u=escape(username)) if username else ""
    if username and status in {"ok", "waiting"}:
        title = "👥 <b>Everyone else: show your answers here in 2 steps</b>"
    else:
        title = "🔗 <b>Show your answers in the group: 2 steps</b>"
    parts = [
        top,
        title,
        f"1️⃣ <b>On Krillion:</b> {where} the bot's owner, since I read answers from their Friends page. "
        "Sign in with Google, choose a username if it asks, then tap Add friend. Leave "
        "“Share my answers with friends” on.",
        "2️⃣ <b>Back here:</b> send /link followed by your <b>Krillion</b> username (not your Telegram one), "
        "e.g. /link squidfan. It's the @name at the top of your Krillion Friends page.",
        "Once a dive closes, your answers show in the question-by-question post of every group "
        "where you pasted that day's result. /unlink to stop.",
    ]
    return "\n\n".join(p for p in parts if p)


def tier_legend() -> str:
    return "\n".join(f"{g} {name} — {pts}" for g, (name, pts) in TIERS.items())


HELP = (
    "🦐 <b>Krillioniesta</b>\n"
    "Play the Daily dive at krillion.io, tap <b>Copy result</b>, paste it here. "
    "I log it and show the standings.\n\n"
    "/today — today's board\n"
    "/week — this week's board (Mon–Sun). /week last for last week\n"
    "/questions — the last finished dive, question by question (only after it closes — no spoilers)\n"
    "/alltime — lifetime table\n"
    "/flops — hall of shame: the 5 worst dives ever\n"
    "/me — your own stats\n"
    "/forfeit — the forfeit jar (add / remove). Lowest weekly total draws one; "
    "/forfeit done ticks yours off.\n"
    "/link yourname — your Krillion username (not Telegram), so your typed answers show "
    "after the dive closes. "
    "/unlink to stop\n"
    "/undo — remove your own last paste if it was wrong\n"
    "/clear — admins: clear a dive, or everything\n"
    "/tiers — what each emoji is worth\n\n"
    "Every board has buttons underneath — tap to switch views without posting again.\n"
    "Every night before the next dive opens I post the day's wrap, and on Sundays the week's result, "
    "forfeit and Flop of the Week. "
    "I'll nudge whoever hasn't dived yet in the evening."
)
