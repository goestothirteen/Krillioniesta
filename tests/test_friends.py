from types import SimpleNamespace

import pytest
from aiohttp import web

from krillionbot import friends, scheduler, views
from krillionbot.db import Player, Store
from krillionbot.friends import FriendsError, clean_username, fetch_friends, parse_friends, remember_answers
from krillionbot.handlers import on_link, render_questions, render_questions_card

STRIP = "🦑🦑🦑🏮🦑🦑🐟"


def rounds(*texts):
    return [{"prompt": "Name it", "tier": "rare" if t else None, "answer": t, "score": 60} for t in texts]


def feed(**over):
    board = [
        {"self": True, "rank": 1, "username": "MarkP", "score": 415, "answers": rounds("axo<lotl", None)},
        {"self": False, "rank": 2, "username": "zoey", "score": 355,
         "answers": rounds("flamingo", " rose  gold ")},
        {"self": False, "rank": 3, "username": "private", "score": 300, "answers": None},
        {"self": False, "rank": None, "username": "notyet", "score": None},
    ]
    return {"date": "2026-11-10", "unlocked": True, "leaderboard": board, **over}


@pytest.fixture
async def store():
    s = Store(":memory:")
    await s.open()
    yield s
    await s.close()


@pytest.fixture
async def site(monkeypatch):
    """A stand-in for the two web addresses; ``state`` decides how it behaves."""
    state = {"feed": feed(), "token_status": 200, "seen": []}

    async def token(req):
        state["seen"].append((req.query["key"], (await req.post())["refresh_token"]))
        return web.json_response({"id_token": "tok"}, status=state["token_status"])

    async def page(req):
        assert req.headers["Authorization"] == "Bearer tok"
        return web.json_response(state["feed"])

    app = web.Application()
    app.add_routes([web.post("/token", token), web.get("/friends", page)])
    runner = web.AppRunner(app)
    await runner.setup()
    tcp = web.TCPSite(runner, "127.0.0.1", 0)
    await tcp.start()
    base = f"http://127.0.0.1:{runner.addresses[0][1]}"
    monkeypatch.setattr(friends, "TOKEN_URL", f"{base}/token")
    monkeypatch.setattr(friends, "FRIENDS_URL", f"{base}/friends")
    yield state
    await runner.cleanup()


def test_parse_friends():
    day = parse_friends(feed())
    assert day and day.dive == 118 and day.unlocked
    assert day.answers == {"markp": ["axo<lotl", None], "zoey": ["flamingo", "rose gold"]}


@pytest.mark.parametrize("bad", [None, [], {}, feed(date=None), feed(date="soon"), feed(leaderboard=None)])
def test_parse_friends_rejects_anything_else(bad):
    assert parse_friends(bad) is None


def test_clean_username():
    assert clean_username(" @MarkP ") == "markp"
    assert clean_username("two words") is None and clean_username("<b>") is None


async def test_fetch_and_store(store: Store, site):
    await remember_answers(store, "webkey|secret")
    assert site["seen"] == [("webkey", "secret")]
    assert await store.answers(118) == {}  # nobody linked, so nothing can be shown
    assert await store.link_krillion(1, "markp")  # linking afterwards still picks them up
    assert await store.answers(118) == {1: {0: "axo<lotl"}}


async def test_failures_are_quiet_and_never_leak_the_session(store: Store, site, caplog):
    site["token_status"] = 400
    with pytest.raises(FriendsError) as e:
        await fetch_friends("webkey|secret")
    assert "secret" not in str(e.value)
    await remember_answers(store, "webkey|secret")
    await remember_answers(store, "nonsense")
    site.update(token_status=200, feed={"hello": 1})
    await remember_answers(store, "webkey|secret")
    assert "save it again" in caplog.text and "changed shape" in caplog.text
    assert "secret" not in caplog.text and "webkey" not in caplog.text


async def test_linking(store: Store):
    assert await store.link_krillion(1, "markp")
    assert not await store.link_krillion(2, "markp")  # can't claim someone else's name
    assert await store.link_krillion(1, "other") and await store.link_krillion(2, "markp")
    assert await store.krillion_username(1) == "other"
    assert await store.unlink_krillion(1) and not await store.unlink_krillion(1)


async def test_board_shows_answers_only_for_linked_people_in_this_chat(store: Store):
    for uid, name in [(1, "Mark"), (2, "Zoey"), (3, "Sam")]:
        await store.upsert_player(-1, Player(uid, name, None))
    await store.add_result(-1, 1, 118, 415, STRIP)
    await store.add_result(-1, 3, 118, 415, STRIP)
    for username, answers in parse_friends(feed()).answers.items():
        await store.save_answers(118, username, answers)
    await store.link_krillion(1, "markp")
    await store.link_krillion(2, "zoey")  # linked, but never pasted here

    text = await render_questions(store, -1, 118)
    assert "🦑 Mark: axo&lt;lotl\n🦑 Sam\n" in text
    assert "flamingo" not in text

    await store.add_result(-2, 3, 118, 415, STRIP)  # a chat with nobody's answers keeps the short layout
    assert "      player 3 🦑" in await render_questions(store, -2, 118)


class FakeBot:
    def __init__(self):
        self.sent = []

    async def send_message(self, chat_id, text):
        assert len(text) <= views.MAX_MESSAGE
        self.sent.append(text)


async def test_big_group_post_is_split(store: Store):
    await store.ensure_chat(-1, "big")
    for uid in range(1, 31):
        await store.upsert_player(-1, Player(uid, f"Person number {uid}", None))
        await store.add_result(-1, uid, 118, 415, STRIP)
        await store.link_krillion(uid, f"user{uid}")
        await store.save_answers(118, f"user{uid}", [f"answer {uid}-{q} " + "x" * 40 for q in range(7)])
    bot = FakeBot()
    await scheduler.wrap_dive(bot, store, -1, 118)
    posts = "\n".join(bot.sent[1:])
    assert len(bot.sent) > 3
    assert all(posts.count(f"answer {u}-{q} ") == 1 for u in range(1, 31) for q in range(7))

    card = await render_questions_card(store, -1, 118)
    assert len(card) <= views.MAX_MESSAGE and "nightly post" in card


def test_split_message():
    assert views.split_message("a\n\nb") == ["a\n\nb"]
    assert views.split_message("aaaa\n\nbbbb", 6) == ["aaaa", "bbbb"]
    assert views.split_message("aaa\nbbb\nccc", 7) == ["aaa\nbbb", "ccc"]


async def test_link_reply_checks_krillion_and_teaches_the_two_steps(store: Store, site, monkeypatch):
    monkeypatch.setattr(friends, "CHECK_CACHE_SECONDS", -1)
    replies = []

    async def reply(text, **_):
        replies.append(text)

    msg = SimpleNamespace(from_user=SimpleNamespace(id=1), reply=reply)
    invite = "https://krillion.io/friends#invite=abc"
    settings = SimpleNamespace(krillion_invite=invite, krillion_session="k|s")

    async def link(args):
        await on_link(msg, SimpleNamespace(args=args), store, settings)
        return replies[-1]

    text = await link(None)
    assert text.startswith("🔗 <b>Show your answers") and site["seen"] == []  # not linked: nothing to check
    assert '<a href="https://krillion.io/friends#invite=abc">' in text
    assert text.index("Add friend") < text.index("/link squidfan")  # they learn their name on Krillion first
    assert "Krillion username" in await link("two words") and await store.krillion_username(1) is None

    assert "can't find <b>@stranger</b>" in await link("stranger")
    assert "Finish today's dive" in await link("notyet")
    assert "Share my answers" in (await link("private")).split("\n\n")[0]
    text = await link("@Zoey")
    assert "All set" in text and "Everyone else" in text and "1️⃣" in text and "2️⃣" in text
    assert "flamingo" not in "".join(replies)  # never spoils the answers
    assert await store.answers(118) == {1: {0: "flamingo", 1: "rose gold"}}

    site["feed"] = feed(unlocked=False, leaderboard=[])  # the owner hasn't finished: don't accuse anyone
    assert "can't check Krillion right now" in await link(None)
    site["token_status"] = 400
    assert "can't check Krillion right now" in await link(None)


async def test_burst_of_checks_is_one_request(store: Store, site, monkeypatch):
    monkeypatch.setattr(friends, "_last", None)
    assert [await friends.check_username(store, "k|s", u) for u in ("zoey", "stranger")] == ["ok", "absent"]
    assert len(site["seen"]) == 1


async def test_linked_people_without_answers_get_one_note(store: Store):
    for uid, name in [(1, "Mark"), (2, "Zoey"), (3, "Sam"), (4, "Blank")]:
        await store.upsert_player(-1, Player(uid, name, None))
        await store.add_result(-1, uid, 118, 415, STRIP)
    for uid, username in [(1, "markp"), (2, "zoeyy"), (4, "blank")]:  # Sam never linked
        await store.link_krillion(uid, username)

    # Nothing came in from anyone: the fetch failed, so nobody is blamed.
    assert "added me" not in await render_questions(store, -1, 118, remind=True)

    await store.save_answers(118, "markp", ["axolotl"] * 7)
    await store.save_answers(118, "blank", [None] * 7)  # connected, just typed nothing
    text = await render_questions(store, -1, 118, remind=True)
    assert text.count("added me on Krillion?") == 1
    assert "🦑 Zoey <i>(no answers from @zoeyy: have you added me" in text
    assert "added me" not in await render_questions(store, -1, 118)  # /questions stays clean

    # Still shown in a group where the only linked person is the one who is stuck.
    await store.add_result(-2, 2, 118, 415, STRIP)
    assert "@zoeyy" in await render_questions(store, -2, 118, remind=True)
