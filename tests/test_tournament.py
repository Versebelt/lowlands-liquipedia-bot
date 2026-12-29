import unittest
from unittest.mock import Mock, patch

import requests

from league_bot.tournament import (
    TournamentApi,
    TournamentError,
    tournament_bracket_embed,
    tournament_match_embed,
    tournament_registration_embed,
    tournament_rules_embed,
)


MATCH = {
    "match_id": "PT-QF1",
    "round": "Quarterfinal",
    "order": 1,
    "player1": "Trekk",
    "player2": "Matedu",
    "best_of": 3,
    "presets": ["https://www.geoguessr.com/party/preset/example", "", ""],
    "highlighted": True,
    "player1_ready": True,
    "player2_ready": False,
    "admin_released": False,
    "status": "Waiting for broadcast",
    "series_score": "0-0",
}


class TournamentTests(unittest.TestCase):
    def test_registration_embed_shows_sheet_status(self):
        embed = tournament_registration_embed(
            {"player": "Trekk", "country": "NL", "status": "Checked In", "checked_in": True, "geoguessr_user_id": "abc123"},
            "checkin",
        )
        self.assertEqual(embed.title, "Check-in confirmed")
        self.assertIn("Trekk", embed.description)
        self.assertEqual(embed.fields[0].value, "Checked In")

    def test_unconfigured_api_fails_without_network_request(self):
        with self.assertRaisesRegex(TournamentError, "not configured"):
            TournamentApi().bracket()

    @patch("league_bot.tournament.requests.post")
    def test_api_posts_authenticated_tournament_action(self, post):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {"ok": True, "data": MATCH}
        post.return_value = response

        result = TournamentApi("https://script.google.com/macros/s/example/exec", "x" * 32).post(
            "ready", match_id="PT-QF1", discord_user_id="123"
        )

        self.assertEqual(result["match_id"], "PT-QF1")
        body = post.call_args.kwargs["json"]
        self.assertEqual(body["secret"], "x" * 32)
        self.assertEqual(body["action"], "ready")

    def test_match_embed_shows_broadcast_lock_and_readiness(self):
        embed = tournament_match_embed(MATCH, rules_url="https://example.com/rules")
        self.assertIn("Trekk", embed.description)
        self.assertIn("De organisatie maakt de party", embed.fields[0].value)
        self.assertIn("Not ready", next(field for field in embed.fields if field.name == "Players").value)
        self.assertFalse(any(field.name in ("Uitslag", "Presets") for field in embed.fields))
        open_card = tournament_match_embed(dict(MATCH, highlighted=False, player2_ready=True, you=1))
        self.assertIn("Dan doet **Matedu** dat", open_card.fields[0].value)
        result_field = next(field for field in open_card.fields if field.name == "Uitslag")
        self.assertIn("/summary", result_field.value)
        self.assertIn("My Activities", result_field.value)
        self.assertTrue(any(field.name == "Reglement" for field in embed.fields))

    def test_public_match_embed_hides_party_link(self):
        live = dict(MATCH, party_url="https://www.geoguessr.com/party/abc123")
        private_text = " ".join(field.value for field in tournament_match_embed(live).fields)
        public_text = " ".join(field.value for field in tournament_match_embed(live, private=False).fields)
        self.assertIn("geoguessr.com/party/abc123", private_text)
        self.assertNotIn("geoguessr.com/party", public_text)
        self.assertIn("/mymatch", public_text)

    @patch("league_bot.tournament.requests.get")
    def test_connection_errors_never_expose_the_secret(self, get):
        secret = "s" * 40
        get.side_effect = requests.ConnectionError(
            f"Max retries exceeded with url: /macros/s/example/exec?secret={secret}&action=match"
        )
        with self.assertRaises(TournamentError) as raised:
            TournamentApi("https://script.google.com/macros/s/example/exec", secret).bracket()
        self.assertNotIn(secret, str(raised.exception))
        self.assertIn("ConnectionError", str(raised.exception))
        self.assertIsNone(raised.exception.__cause__)

    @patch("league_bot.tournament.requests.get")
    def test_http_errors_report_only_the_status(self, get):
        secret = "s" * 40
        response = Mock(status_code=503)
        response.raise_for_status.side_effect = requests.HTTPError(
            f"503 Server Error for url: https://script.google.com/macros/s/example/exec?secret={secret}",
            response=response,
        )
        get.return_value = response
        with self.assertRaises(TournamentError) as raised:
            TournamentApi("https://script.google.com/macros/s/example/exec", secret).bracket()
        self.assertNotIn(secret, str(raised.exception))
        self.assertIn("HTTP 503", str(raised.exception))

    def test_bracket_embed_groups_rounds_and_marks_highlighted_match(self):
        embed = tournament_bracket_embed(
            {"config": {"Tournament Name": "Practice Cup"}, "matches": [MATCH]}
        )
        self.assertEqual(embed.title, "Practice Cup")
        self.assertEqual(embed.fields[0].name, "Quarterfinal")
        self.assertIn("📺", embed.fields[0].value)

    def test_bracket_embed_shows_checkin_window(self):
        embed = tournament_bracket_embed({
            "config": {
                "Tournament Name": "Practice Cup",
                "Check-in Opens At": "2026-12-14T17:00:00Z",
                "Check-in Closes At": "2026-12-14T17:55:00Z",
            },
            "matches": [],
        })
        field = next(field for field in embed.fields if field.name == "Check-in")
        self.assertIn("<t:", field.value)
        self.assertIn(" tot ", field.value)

    def test_rules_embed_links_current_regulations(self):
        embed = tournament_rules_embed(
            {"config": {"Tournament Name": "Practice Cup", "Rules URL": "https://example.com/rules"}}
        )
        self.assertEqual(embed.url, "https://example.com/rules")
        self.assertIn("volledige toernooireglement", embed.description)


if __name__ == "__main__":
    unittest.main()


class RegistrationDmTests(unittest.IsolatedAsyncioTestCase):
    async def test_dm_is_sent_with_confirmation(self):
        from league_bot.tournament import send_registration_dm

        class User:
            sent = None
            async def send(self, embed):
                self.sent = embed

        user = User()
        ok = await send_registration_dm(user, {"player": "Tester", "country": "NL", "province": "Overijssel", "status": "Registered", "created": True})
        self.assertTrue(ok)
        self.assertEqual(user.sent.title, "You are registered!")
        self.assertIn("Overijssel", user.sent.description)

    async def test_closed_dms_do_not_break_registration(self):
        import discord
        from unittest.mock import MagicMock
        from league_bot.tournament import send_registration_dm

        class User:
            async def send(self, embed):
                raise discord.Forbidden(MagicMock(status=403), "Cannot send messages to this user")

        self.assertFalse(await send_registration_dm(User(), {"player": "Tester", "country": "BE"}))


class DmCommandTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_own_registration_commands_work_in_dms(self):
        import os
        from unittest.mock import AsyncMock
        os.environ.setdefault("DISCORD_GUILD_ID", "1")
        from league_bot import bot

        calls = []
        with patch.object(bot, "handle_prefix_command", AsyncMock(side_effect=lambda m: calls.append(m.content))):
            for content in ("!unregister", "!uitschrijven", "!checkin", "!mymatch", "!standings", "!reminders off", "hallo"):
                message = Mock(content=content, guild=None)
                message.author.bot = False
                await bot.LowlandsClient.on_message(Mock(guild_id=1), message)
        self.assertEqual(calls, ["!unregister", "!uitschrijven", "!checkin", "!mymatch"])

    def test_confirmation_dm_points_to_a_command_that_works_there(self):
        from league_bot.tournament import tournament_registration_dm_embed

        footer = tournament_registration_dm_embed({"player": "T", "country": "NL"}).footer.text
        self.assertIn("!unregister", footer)
        self.assertNotIn("/unregister", footer)


class LeagueOffSeasonTests(unittest.IsolatedAsyncioTestCase):
    def test_overview_leaves_out_league_commands_off_season(self):
        import os
        os.environ.setdefault("DISCORD_GUILD_ID", "1")
        from league_bot import bot

        pages = bot.visible_command_pages(bot.COMMAND_PAGES_ALL, False)
        shown = [c[0] for _, sections in pages for _, commands in sections for c in commands]
        self.assertIn("/commands", shown)
        self.assertTrue(any("/register" in c for c in shown))
        self.assertTrue(any("/uitslagbevestigen" in c for c in shown))
        self.assertFalse(any(c.lstrip("/").split()[0] in bot.LEAGUE_COMMANDS for c in shown))
        self.assertEqual(pages[-1][0], "Beheer")  # the admin page stays last
        self.assertEqual(bot.visible_command_pages(bot.COMMAND_PAGES_ALL, True), bot.COMMAND_PAGES_ALL)

    async def test_league_command_gets_break_message(self):
        import os
        from unittest.mock import AsyncMock
        os.environ.setdefault("DISCORD_GUILD_ID", "1")
        from league_bot import bot

        message = Mock(content="!standings")
        message.reply = AsyncMock()
        with patch.object(bot, "LEAGUE_ENABLED", False):
            await bot.handle_prefix_command(message)
        message.reply.assert_awaited_once()
        self.assertIn("September", message.reply.await_args.args[0])


class BotStatusTests(unittest.TestCase):
    def test_parse_status_with_and_without_type(self):
        import os
        os.environ.setdefault("DISCORD_GUILD_ID", "1")
        from league_bot import bot

        self.assertEqual(bot.parse_status("watching de Oliebollen Open"), ("watching", "de Oliebollen Open"))
        self.assertEqual(bot.parse_status("kijkt naar de finale"), ("watching", "naar de finale"))
        self.assertEqual(bot.parse_status("Oliebollen Open · 27 dec"), ("playing", "Oliebollen Open · 27 dec"))
        self.assertEqual(bot.parse_status("watching"), ("playing", "watching"))

    def test_status_survives_the_config_channel_topic(self):
        import os
        os.environ.setdefault("DISCORD_GUILD_ID", "1")
        from league_bot import bot
        from league_bot.admin_config import AdminConfig, decode_topic, encode_topic

        config = AdminConfig(status_text="x" * 128, status_type="competing")
        topic = encode_topic(config)
        self.assertLessEqual(len(topic), 1024)  # Discord's channel topic limit
        back = decode_topic(topic)
        self.assertEqual((back.status_text, back.status_type), ("x" * 128, "competing"))
        self.assertEqual(bot.status_activity(AdminConfig()).name, bot.PRESENCE)
