import asyncio
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, Mock, patch

os.environ.setdefault("DISCORD_GUILD_ID", "1")
from league_bot import bot
from league_bot.match_help import next_step, opened_matches, opponent_text, submission_text
from league_bot.tournament import tournament_bracket_embed, tournament_match_embed

BASE = {"match_id": "cup-R1-M1", "round": "Round of 16", "order": 1, "player1": "Anna", "player2": "Bas", "best_of": 3,
        "presets": ["https://www.geoguessr.com/party/preset/one", "https://www.geoguessr.com/party/preset/two", "https://www.geoguessr.com/party/preset/three"],
        "highlighted": False, "admin_released": False, "player1_ready": False, "player2_ready": False,
        "status": "Waiting for players", "series_score": "0-0", "party_url": "", "winner": "", "you": 1, "opponent_discord_user_id": "222222"}
NOW = datetime(2027, 2, 13, 13, 0, tzinfo=timezone.utc)
CONFIG = {"Start At": "2027-02-13T12:00:00Z"}


def m(**changes):
    return {**BASE, **changes}


class NextStepTests(unittest.TestCase):
    def test_every_moment_tells_the_player_what_to_do(self):
        party = "https://www.geoguessr.com/join/ABCDE"
        for match, expected in (
            (m(player2="TBD"), "nog niet bekend"),
            (m(), "Klik op **Ready**"),
            (m(player1_ready=True), "Wacht tot **Bas**"),
            (m(player1_ready=True, player2_ready=True), "Maak de party met de **Game 1 preset**"),
            (m(player1_ready=True, player2_ready=True, you=2), "**Anna** maakt de party"),
            (m(party_url=party, status="Live"), "na elke game"),
            (m(highlighted=True), "op stream"),
            (m(highlighted=True, party_url=party), "de organisatie verwerkt de uitslag"),
            (m(status="Complete", winner="Bas", series_score="1-2"), "**Bas** wint met 1-2"),
        ):
            self.assertIn(expected, next_step(match))

    def test_card_fits_discord_with_the_longest_names(self):
        card = tournament_match_embed(m(player1="A" * 60, player2="B" * 60, player1_ready=True, player2_ready=True), "https://x.nl/b", "https://x.nl/r")
        self.assertTrue(all(len(f.value) <= 1024 for f in card.fields))
        self.assertLess(len(card), 6000)

    def test_bracket_leaves_out_walkovers_and_never_overflows(self):
        many = [m(match_id=f"cup-R1-M{i}", order=i, player1="Speler met lange naam", player2="Nog een lange naam") for i in range(32)]
        embed = tournament_bracket_embed({"config": {}, "matches": [m(player2="BYE", status="Complete")] + many})
        self.assertNotIn("BYE", embed.fields[0].value)
        self.assertLessEqual(len(embed.fields[0].value), 1024)
        self.assertIn("en nog", embed.fields[0].value)


class SubmissionTests(unittest.TestCase):
    def test_player_hears_what_happened_to_the_link(self):
        done = {"status": "Confirmed (automatic)", "mode": "Moving", "winner": "Anna", "problem": ""}
        self.assertIn("**Anna** wint Moving. De stand is 1-0", submission_text(m(series_score="1-0", submission=done)))
        self.assertIn("wint de wedstrijd met 2-0", submission_text(m(series_score="2-0", status="Complete", winner="Anna", submission=done)))
        self.assertIn("niet door jullie twee", submission_text(m(submission={"status": "Pending review", "problem": "duel between other players"})))
        self.assertIn("binnen ongeveer 5 minuten", submission_text(m(submission={"status": "Pending review", "problem": ""})))
        self.assertIn("al ingestuurd", submission_text(m(submission={"status": "Duplicate", "problem": ""})))
        self.assertEqual(submission_text(m()), "", "an older sheet script does not report it")

    def test_opponent_messages(self):
        ready = opponent_text(m(player1_ready=True), "ready")
        self.assertIn("**Anna** is Ready", ready)
        self.assertIn("Klik op **Ready**", ready)
        self.assertIn("join/ABC", opponent_text(m(party_url="https://www.geoguessr.com/join/ABC", status="Live"), "party"))
        self.assertEqual(opponent_text(m(submission={"status": "Pending review", "problem": "x"}), "result"), "")
        self.assertEqual(opponent_text(m(you=None), "ready"), "")


class OpenedTests(unittest.TestCase):
    def test_only_new_pairs_after_the_start(self):
        self.assertEqual(opened_matches(None, [m()], CONFIG, NOW - timedelta(hours=2)), ([], set()))
        opened, known = opened_matches(set(), [m(), m(match_id="cup-R2-M1", player2="TBD")], CONFIG, NOW)
        self.assertEqual([x["match_id"] for x in opened], ["cup-R1-M1"])
        self.assertEqual(opened_matches(known, [m()], CONFIG, NOW)[0], [])
        self.assertEqual([x["match_id"] for x in opened_matches(known, [m(), m(match_id="cup-R2-M1")], CONFIG, NOW)[0]], ["cup-R2-M1"])

    def test_restart_or_missing_start_time_messages_nobody(self):
        self.assertEqual(opened_matches(None, [m()], CONFIG, NOW)[0], [])
        self.assertEqual(opened_matches(set(), [m()], {}, NOW)[0], [])
        self.assertEqual(opened_matches(set(), [m(status="Live"), m(match_id="b", player2="BYE")], CONFIG, NOW)[0], [])


class BotFlowTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.client = bot.client
        self.client.cards.clear(); self.client.told.clear(); self.client.changed.clear()

    async def test_presets_are_there_before_anyone_is_ready_but_not_on_stream(self):
        labels = lambda match: [item.label for item in bot.TournamentMatchView(match).children]
        self.assertIn("Game 1 preset", labels(m()))
        self.assertNotIn("Game 1 preset", labels(m(highlighted=True)))
        self.assertIn("Vernieuwen", labels(m()))
        view = bot.TournamentMatchView(m(player1_ready=True))
        self.assertTrue(view.ready.disabled)
        self.assertTrue(view.party.disabled)
        self.assertFalse(bot.TournamentMatchView(m(player2_ready=True)).ready.disabled)

    async def test_click_updates_the_open_card_of_the_other_player_and_sends_one_dm(self):
        message, user = Mock(edit=AsyncMock()), Mock(send=AsyncMock())
        self.client.remember_card(222222, m(you=2, opponent_discord_user_id="111111"), message)
        clicked = m(player1_ready=True)
        with patch.object(self.client, "get_user", return_value=user), patch.object(self.client, "loop", asyncio.get_running_loop()):
            self.client.tell_opponent_soon(clicked, "ready")
            self.client.tell_opponent_soon(clicked, "ready")
            for _ in range(10):
                await asyncio.sleep(0)
        message.edit.assert_awaited_once()
        self.assertIn("Klik op **Ready**", message.edit.await_args.kwargs["embed"].fields[0].value)
        shown = self.client.cards[("cup-R1-M1", 222222)][1]
        self.assertEqual((shown["you"], shown["opponent_discord_user_id"], shown["player1_ready"]), (2, "111111", True))
        user.send.assert_awaited_once()

    async def test_late_poll_does_not_undo_a_click(self):
        message = Mock(edit=AsyncMock())
        self.client.remember_card(1, m(player1_ready=True), message)
        self.client.changed["cup-R1-M1"] = bot.time.monotonic()
        await self.client.refresh_cards(m(), polled=True)
        message.edit.assert_not_awaited()

    async def test_closed_dms_are_no_problem(self):
        user = Mock(send=AsyncMock(side_effect=bot.discord.Forbidden(Mock(status=403), "closed")))
        with patch.object(self.client, "get_user", return_value=user):
            self.assertFalse(await self.client.send_dm("222222", "hoi"))
        self.assertFalse(await self.client.send_dm("", "hoi"))

    async def test_exclamation_mark_points_to_slash_in_the_server_and_works_in_a_dm(self):
        message = Mock(content="!mymatch"); message.reply = AsyncMock()
        await bot.handle_prefix_command(message)
        self.assertEqual(message.reply.await_args.args[0], bot.USE_SLASH)
        private = Mock(content="!mymatch", guild=None); private.reply = AsyncMock(); private.author.id = 5
        with patch.object(self.client.tournament.__class__, "match_for_user", return_value=m()):
            await bot.handle_prefix_command(private)
        self.assertIn("embed", private.reply.await_args.kwargs)

    async def test_opened_match_reaches_both_players_unless_hidden(self):
        players = [{"player": "Anna", "discord_user_id": "111111"}, {"player": "Bas", "discord_user_id": "222222"}]
        with patch.object(self.client, "send_dm", AsyncMock()) as dm, patch.object(bot.asyncio, "sleep", AsyncMock()):
            with patch.object(self.client.tournament.__class__, "post", return_value={"hidden": False, "players": players}):
                await self.client.announce_opened([m()])
            self.assertEqual([c.args[0] for c in dm.await_args_list], ["111111", "222222"])
            self.assertIn("tegen **Anna**", dm.await_args_list[1].args[1])
            dm.reset_mock()
            with patch.object(self.client.tournament.__class__, "post", return_value={"hidden": True, "players": players}):
                await self.client.announce_opened([m()])
            dm.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
