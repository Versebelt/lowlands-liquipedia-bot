"""24/7 Discord application for Lowlands League."""

from __future__ import annotations

import asyncio
import base64
from datetime import datetime, timezone
import logging
import math
import os
import secrets
import time
import discord
from aiohttp import ClientSession, ClientTimeout, web
from discord import app_commands

from .admin_config import AdminConfig, CONFIG_CHANNEL_NAME, decode_topic, encode_topic
from .announcements import (
    HIDDEN_PREFIX,
    NOT_PUBLIC,
    announcements as tournament_announcements,
    kinds_for as announcement_kinds,
    baseline as announcement_baseline,
    is_hidden,
    results_text,
)
from .match_help import CLOSED, opened_matches, opened_text, opponent_text, show_presets, submission_text
from .sheets import DEFAULT_SPREADSHEET_ID, PublicSheet, SheetError, display_number
from .roles import SYNC_SECONDS as ROLE_SYNC_SECONDS, apply_registration_role, sync_tournament_roles
from .tournament import (
    send_registration_dm,
    TournamentApi,
    TournamentError,
    tournament_bracket_embed,
    tournament_match_embed,
    tournament_registration_embed,
    tournament_rules_embed,
)

PUBLIC_URL = os.environ.get(
    "GEONEDERLAND_LEAGUE_URL", "https://geonederland.gg/leagues.html"
).strip()
BLUE = 0x1E9DDB
ORANGE = 0xE75325
YELLOW = 0xEFAC1F
CHARCOAL = 0x111111
LINK_PREFIX = "LLBOT_LINK_V1:"
DM_COMMANDS = {"unregister", "uitschrijven", "checkin", "inchecken", "mymatch", "mijnwedstrijd"}
USE_SLASH = (
    "Gebruik **`/mymatch`** met een schuine streep: typ `/`, kies **mymatch** en druk op Enter. Alleen jij ziet dan het antwoord, met je presets en knoppen.\n"
    "*Please use `/mymatch` with a slash. Only you will see the reply, with your presets and buttons.*"
)
# Discord lets the bot change a private reply for 15 minutes.
CARD_SECONDS = 14 * 60
NO_MATCH = (
    "Je hebt nu geen wedstrijd. Ben je nog in het toernooi, dan krijg je een DM zodra je volgende wedstrijd klaarstaat.\n"
    "*You have no active match. Still in the tournament? You will get a DM as soon as your next match is open.*"
)
# The Lowlands League is off-season: its commands are hidden until LOWLANDS_LEAGUE_ENABLED=true is set on Render.
LEAGUE_ENABLED = os.environ.get("LOWLANDS_LEAGUE_ENABLED", "").strip().lower() in {"1", "true", "yes", "on"}
LEAGUE_COMMANDS = {
    "standings", "player", "week", "stats", "compare", "cutoff", "mode", "form", "country", "randommatch", "matchup",
    "linkplayer", "whoami", "movers", "battle", "nations", "recap", "achievements", "milestones", "predict",
    "prediction", "setupreminders", "setreminderrole", "reminders", "testreminder",
}
LEAGUE_BREAK = "The Lowlands League is on break; these commands return when the new season starts in September."
COMMAND_PAGES = (
    ("Start & competitie", (
        ("Aan de slag", (
            ("/commands", "!commands", "Open this overview"),
            ("/ping", "!ping", "Check bot status and latency"),
        )),
        ("Jouw profiel", (
            ("/linkplayer name", "!linkplayer <name>", "Link Discord to your league player"),
            ("/whoami", "!whoami", "Open your personal dashboard"),
            ("/player name", "!player <name>", "Quick player overview"),
            ("/stats name", "!stats <name>", "Detailed player card and form"),
        )),
        ("Competitie", (
            ("/standings", "!standings", "Browse the complete standings"),
            ("/week number", "!week <1-10>", "Seeds, status and deadline"),
            ("/cutoff", "!cutoff", "Current playoff qualification line"),
        )),
    )),
    ("Statistieken", (
        ("Ranglijsten", (
            ("/mode mode", "!mode <Moving|NM|NMPZ>", "Mode-specific top five"),
            ("/country country", "!country <NL|BE|LU>", "Country leaderboard"),
            ("/form", "!form", "Strongest recent form"),
            ("/movers", "!movers", "Weekly rises and falls"),
            ("/battle", "!battle", "Closest playoff-cutoff battle"),
            ("/nations", "!nations", "Benelux Nations Cup"),
        )),
        ("Verhalen & records", (
            ("/recap", "!recap", "Latest weekly recap"),
            ("/achievements", "!achievements", "Live season awards"),
            ("/milestones", "!milestones", "Records and milestones"),
        )),
        ("Vergelijken", (
            ("/compare player_one player_two", "!compare <name 1> | <name 2>", "Compare two players"),
            ("/predict player_one player_two", "!predict <name 1> | <name 2>", "Form-based prediction"),
            ("/randommatch", "!randommatch", "Generate a random matchup"),
        )),
    )),
    ("Toernooien", (
        ("Deelnemers", (
            ("/inschrijven · /register", "!inschrijven · !register", "Inschrijven voor het toernooi"),
            ("/inchecken · /checkin", "!inchecken · !checkin", "Aanwezigheid bevestigen"),
            ("/uitschrijven · /unregister", "!uitschrijven · !unregister", "Inschrijving intrekken"),
        )),
        ("Wedstrijden", (
            ("/mijnwedstrijd · /mymatch", "!mijnwedstrijd · !mymatch", "Je actieve wedstrijd openen"),
            ("/schema · /bracket", "!schema · !bracket", "Het actuele toernooischema tonen"),
            ("/reglement · /rules", "!reglement · !rules", "Het actuele toernooireglement openen"),
        )),
    )),
    ("Beheer", (
        ("Herinneringen", (
            ("/adminconfig", "!adminconfig", "Show reminder configuration"),
            ("/setupreminders #channel @role", "!setupreminders #channel @role", "Configure channel and role"),
            ("/setannouncement #channel", "!setannouncement #channel", "Change announcement channel"),
            ("/setreminderrole @role", "!setreminderrole @role", "Change reminder role"),
            ("/reminders enabled", "!reminders <on|off>", "Pause or resume reminders"),
            ("/testreminder", "!testreminder", "Send a mention-free test"),
        )),
        ("Toernooibeheer", (
            ("/wedstrijdvrijgeven", "!wedstrijdvrijgeven", "Uitgelichte wedstrijd laten starten"),
            ("/wedstrijduitlichten", "!wedstrijduitlichten", "Broadcastwedstrijd instellen"),
            ("/uitslagbevestigen", "!uitslagbevestigen", "Uitslag bevestigen en winnaar doorplaatsen"),
            ("!syncroles", "!syncroles", "Toernooirol nu gelijktrekken met de sheet"),
            ("!setstatus", "!setstatus", "Status van de bot aanpassen (bijv. !setstatus watching de Oliebollen Open)"),
        )),
    )),
)
PRESENCE = "Lowlands League Season 2" if LEAGUE_ENABLED else "GeoNederland tournaments"
# !setstatus [playing|watching|listening|competing] <text>
STATUS_TYPES = {
    "playing": discord.ActivityType.playing, "speelt": discord.ActivityType.playing,
    "watching": discord.ActivityType.watching, "kijkt": discord.ActivityType.watching,
    "listening": discord.ActivityType.listening, "luistert": discord.ActivityType.listening,
    "competing": discord.ActivityType.competing, "doetmee": discord.ActivityType.competing,
}
STATUS_LABELS = {"playing": "Playing", "watching": "Watching", "listening": "Listening to", "competing": "Competing in"}


def status_activity(config: AdminConfig) -> discord.Activity:
    kind = config.status_type if config.status_type in STATUS_LABELS else "playing"
    return discord.Activity(type=STATUS_TYPES[kind], name=(config.status_text or PRESENCE)[:128])


def parse_status(argument: str) -> tuple[str, str]:
    """'watching de Oliebollen Open' -> ('watching', 'de Oliebollen Open'); no type word -> playing."""
    first, _, rest = argument.strip().partition(" ")
    kind = STATUS_TYPES.get(first.casefold())
    if kind is not None and rest.strip():
        name = next(key for key, value in STATUS_TYPES.items() if value == kind and key in STATUS_LABELS)
        return name, rest.strip()[:128]
    return "playing", argument.strip()[:128]


def visible_command_pages(pages: tuple, league: bool) -> tuple:
    """Off-season: leave the league commands out of /commands (empty sections and pages go too)."""
    if league:
        return pages
    out = []
    for title, sections in pages:
        kept = []
        for name, commands in sections:
            commands = tuple(c for c in commands if c[0].lstrip("/").split()[0] not in LEAGUE_COMMANDS)
            if commands:
                kept.append((name, commands))
        if kept:
            out.append((title.replace(" & competitie", ""), tuple(kept)))
    return tuple(out)


COMMAND_PAGES_ALL = COMMAND_PAGES
COMMAND_PAGES = visible_command_pages(COMMAND_PAGES_ALL, LEAGUE_ENABLED)
ADMIN_COMMANDS = (
    ("/adminconfig", "!adminconfig", "Show the active reminder configuration"),
    ("/setupreminders #channel @role", "!setupreminders #channel @role", "Configure channel and role together"),
    ("/setannouncement #channel", "!setannouncement #channel", "Set the announcement channel"),
    ("/setreminderrole @role", "!setreminderrole @role", "Set the Friday reminder role"),
    ("/reminders enabled", "!reminders <on|off>", "Enable or disable automatic reminders"),
    ("/testreminder", "!testreminder", "Send a mention-free test to the configured channel"),
)


def required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing environment variable: {name}")
    return value


def pretty_stat(value: str, fallback: str = "—") -> str:
    value = str(value or "").strip()
    if not value:
        return fallback
    return value[:-2] if value.endswith(",0") else value


def stat_value(value: str) -> float:
    value = str(value or "").strip().replace(" ", "")
    if "," in value:
        value = value.replace(".", "").replace(",", ".")
    try:
        return float(value)
    except ValueError:
        return 0.0


def sparkline(values: list[str]) -> str:
    parsed = [stat_value(value) for value in values if value]
    if not parsed:
        return "—"
    blocks = "▁▂▃▄▅▆▇█"
    low, high = min(parsed), max(parsed)
    if low == high:
        return blocks[3] * len(parsed)
    return "".join(blocks[round((value - low) / (high - low) * 7)] for value in parsed)


def recent_weekly(row: dict[str, object], count: int = 3) -> list[str]:
    return [str(value) for value in row.get("weekly", []) if str(value or "").strip()][-count:]


def recent_score(row: dict[str, object]) -> float:
    values = recent_weekly(row)
    return sum(stat_value(value) for value in values) / len(values) if values else 0.0


def country_code(country: str) -> str:
    key = str(country or "").strip().casefold()
    return {
        "nederland": "nl", "netherlands": "nl", "dutch": "nl", "nl": "nl",
        "belgië": "be", "belgie": "be", "belgium": "be", "belgique": "be", "be": "be",
        "luxemburg": "lu", "luxembourg": "lu", "lu": "lu",
        "duitsland": "de", "germany": "de", "de": "de",
        "frankrijk": "fr", "france": "fr", "fr": "fr",
        "polen": "pl", "poland": "pl", "pl": "pl",
        "united kingdom": "gb", "uk": "gb", "gb": "gb",
    }.get(key, key if len(key) == 2 and key.isalpha() else "")


def flag(country: str) -> str:
    code = country_code(country).upper()
    return "".join(chr(127397 + ord(letter)) for letter in code) if len(code) == 2 else "🌐"


def linked_player(row: dict[str, object]) -> str:
    name = str(row.get("player") or "Unknown")
    url = str(row.get("profile_url") or "")
    return f"[{name}]({url})" if url else name


def enrich_profile(row: dict[str, object]) -> dict[str, object]:
    profile = client.sheet.profile(str(row.get("player") or ""))
    row.update({key: value for key, value in profile.items() if value})
    return row


class LowlandsClient(discord.Client):
    def __init__(self) -> None:
        intents = discord.Intents.none()
        intents.guilds = True
        intents.guild_messages = True
        intents.members = True
        intents.message_content = True
        intents.dm_messages = True  # !unregister and !checkin in the bot's DMs
        super().__init__(intents=intents)
        self.tree = app_commands.CommandTree(self)
        self.sheet = PublicSheet(os.environ.get("LOWLANDS_SPREADSHEET_ID", DEFAULT_SPREADSHEET_ID))
        self.tournament = TournamentApi.from_env()
        self.guild_id = int(required_env("DISCORD_GUILD_ID"))
        self.links: tuple[str, str] = ("", "")  # bracket and rules, for the match card
        # Open private match cards: (match ID, user ID) -> (message, match as shown, opened at).
        self.cards: dict[tuple[str, int], tuple[object, dict, float]] = {}
        self.changed: dict[str, float] = {}  # match ID -> when a player last changed it through the bot
        self.told: set[tuple[str, str, str]] = set()

    async def setup_hook(self) -> None:
        guild = discord.Object(id=self.guild_id)
        if not LEAGUE_ENABLED:
            for name in LEAGUE_COMMANDS:
                self.tree.remove_command(name)
        self.tree.copy_global_to(guild=guild)
        await self.tree.sync(guild=guild)
        self.loop.create_task(self.keep_render_awake())
        self.loop.create_task(self.announce_tournament())
        self.loop.create_task(self.keep_tournament_roles())

    def use_links(self, config: dict) -> None:
        self.links = (str(config.get("Public Bracket URL") or ""), str(config.get("Rules URL") or ""))

    def remember_card(self, user_id: int, match: dict, message: object) -> None:
        if message is not None:
            self.cards[(str(match.get("match_id") or ""), user_id)] = (message, dict(match), time.monotonic())

    async def refresh_cards(self, match: dict, *, polled: bool = False) -> None:
        """Show a change right away in every open /mymatch of this match, without anyone typing it again."""
        if polled and time.monotonic() - self.changed.get(str(match.get("match_id")), -60) < 30:
            return  # the poll may have started before this click and still hold the old state
        for key, (message, shown, opened) in list(self.cards.items()):
            if time.monotonic() - opened > CARD_SECONDS:
                self.cards.pop(key, None)
                continue
            if key[0] != str(match.get("match_id") or ""):
                continue
            # Keep the side of the player who opened the card; the update can come from the other player or the sheet.
            fresh = {**shown, **{k: v for k, v in match.items() if k not in PERSONAL}}
            if fresh == shown:
                continue
            try:
                await message.edit(**match_card(fresh))
                if self.cards.get(key, (None,))[0] is message:
                    self.cards[key] = (message, fresh, opened)
            except (discord.HTTPException, OSError, TimeoutError):
                self.cards.pop(key, None)

    async def send_dm(self, user_id: object, text: str) -> bool:
        """Best effort: a player with closed DMs still has /mymatch."""
        if not text or not str(user_id or "").isdigit():
            return False
        try:
            user = self.get_user(int(user_id)) or await self.fetch_user(int(user_id))
            await user.send(text, allowed_mentions=discord.AllowedMentions.none())
            return True
        except (discord.HTTPException, OSError, TimeoutError):
            logging.info("A tournament DM could not be delivered")
            return False

    def tell_opponent_soon(self, match: dict, action: str) -> None:
        """Update open cards and message the other player in the background, so the clicker never waits for it."""
        self.changed[str(match.get("match_id"))] = time.monotonic()

        async def run() -> None:
            await self.refresh_cards(match)
            you = match.get("you")
            detail = str(match.get("party_url")) if action == "party" else str(match.get("series_score")) if action == "result" else str(you)
            key = (str(match.get("match_id")), action, detail)
            text = opponent_text(match, action)
            if text and key not in self.told:
                self.told.add(key)
                await self.send_dm(match.get("opponent_discord_user_id"), text)
        self.loop.create_task(run())

    async def announce_opened(self, opened: list[dict]) -> None:
        """DM both players of a match whose opponents just became known."""
        try:
            data = await asyncio.to_thread(self.tournament.post, "role_sync")
        except TournamentError as exc:
            logging.warning("Match messages: %s", exc)
            return
        if data.get("hidden"):
            return
        ids = {str(p.get("player") or ""): p.get("discord_user_id") for p in data.get("players") or []}
        for match in opened:
            for side in (1, 2):
                await self.send_dm(ids.get(str(match.get(f"player{side}"))), opened_text(match, side))
                await asyncio.sleep(1)

    def update_role_soon(self, user_id: int, registration: dict) -> None:
        """Give or take the tournament role in the background, so the reply to the player is not delayed."""
        self.loop.create_task(apply_registration_role(self.get_guild(self.guild_id), self.tournament, user_id, registration))

    async def keep_tournament_roles(self) -> None:
        """Every few minutes: the tournament role matches the sheet (website sign-ups, edits in the sheet)."""
        if not self.tournament.configured:
            return
        await self.wait_until_ready()
        while not self.is_closed():
            try:
                await sync_tournament_roles(self.get_guild(self.guild_id), self.tournament)
            except Exception:
                logging.exception("Tournament role sync failed")
            await asyncio.sleep(ROLE_SYNC_SECONDS)

    async def announce_tournament(self) -> None:
        """Every minute: post new tournament moments (now on stream, results, starting soon) once."""
        if not self.tournament.configured:
            logging.info("Tournament announcements disabled: no tournament API configured")
            return
        await self.wait_until_ready()
        state = None
        known: set[str] | None = None
        while not self.is_closed():
            try:
                payload = await asyncio.to_thread(self.tournament.bracket)
                matches = [match for match in payload.get("matches") or [] if isinstance(match, dict)]
                now = datetime.now(timezone.utc)
                self.use_links(payload.get("config") or {})
                for match in matches:
                    await self.refresh_cards(match, polled=True)
                opened, known = opened_matches(known, matches, payload.get("config") or {}, now)
                if opened and not is_hidden(payload.get("config") or {}):
                    self.loop.create_task(self.announce_opened(opened))
                if state is None:
                    # First poll after a (re)start: what already happened is not announced again.
                    state = announcement_baseline(matches, now)
                else:
                    tournament_config = payload.get("config") or {}
                    stream_url = str(tournament_config.get("Stream URL") or "")
                    guild = self.get_guild(self.guild_id)
                    config = await read_admin_config(guild) if guild else AdminConfig()
                    kinds = announcement_kinds(config.tournament_announcement_mode)
                    messages, state = tournament_announcements(state, matches, now, stream_url, kinds)
                    hidden = is_hidden(tournament_config)
                    if hidden:
                        # Practice run: the same messages, but only in the admin-only configuration channel.
                        channel = await config_channel(guild) if guild else None
                    else:
                        channel = guild.get_channel(int(config.announcement_channel_id)) if guild and config.announcement_channel_id else None
                    if messages and config.tournament_announcements and isinstance(channel, discord.TextChannel):
                        for text in messages:
                            await channel.send((HIDDEN_PREFIX if hidden else "") + text, allowed_mentions=discord.AllowedMentions.none())
            except TournamentError as exc:
                logging.warning("Tournament announcements: %s", exc)
            except (discord.HTTPException, ValueError) as exc:
                logging.warning("Tournament announcements could not be sent: %s", exc)
            await asyncio.sleep(60)

    async def keep_render_awake(self) -> None:
        """Prevent a Render Free web service from sleeping between Discord events."""
        service_url = os.environ.get("RENDER_EXTERNAL_URL", "").rstrip("/")
        if not service_url:
            logging.info("Render self-keepalive disabled outside Render")
            return

        timeout = ClientTimeout(total=30)
        await asyncio.sleep(60)
        async with ClientSession(timeout=timeout) as session:
            while not self.is_closed():
                try:
                    async with session.get(f"{service_url}/health") as response:
                        await response.read()
                        logging.info("Render self-keepalive returned HTTP %s", response.status)
                except (TimeoutError, OSError) as exc:
                    logging.warning("Render self-keepalive failed: %s", exc)
                await asyncio.sleep(10 * 60)

    async def on_ready(self) -> None:
        logging.info("Connected as %s (%s)", self.user, self.user.id if self.user else "unknown")
        await self.apply_status()

    async def apply_status(self) -> None:
        guild = self.get_guild(self.guild_id)
        try:
            config = await read_admin_config(guild) if guild else AdminConfig()
        except discord.HTTPException:
            config = AdminConfig()
        await self.change_presence(activity=status_activity(config))

    async def on_disconnect(self) -> None:
        logging.warning("Discord gateway disconnected; waiting for automatic reconnect")

    async def on_resumed(self) -> None:
        logging.info("Discord gateway session resumed")
        await self.apply_status()

    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or not message.content.startswith("!"):
            return
        if message.guild is None:
            # In a DM only the player's own registration commands work (the confirmation DM points to !unregister).
            if message.content[1:].strip().partition(" ")[0].casefold() in DM_COMMANDS:
                await handle_prefix_command(message)
            return
        if message.guild.id != self.guild_id:
            return
        await handle_prefix_command(message)


client = LowlandsClient()
# Only right for the player who asked; never copied to somebody else's card.
PERSONAL = {"you", "opponent_discord_user_id", "submission"}


def match_card(match: dict) -> dict:
    return {"embed": tournament_match_embed(match, *client.links), "view": TournamentMatchView(match)}


class TournamentUrlModal(discord.ui.Modal):
    url = discord.ui.TextInput(label="GeoGuessr URL", placeholder="https://www.geoguessr.com/...", max_length=500)

    def __init__(self, match_id: str, action: str, title: str) -> None:
        super().__init__(title=title)
        if action == "result":
            self.url.label = "Uitslagpagina van de game / Result page"
            self.url.placeholder = "https://www.geoguessr.com/duels/.../summary"
        self.match_id = match_id
        self.action = action

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        try:
            match = await asyncio.to_thread(
                client.tournament.post,
                self.action,
                match_id=self.match_id,
                discord_user_id=str(interaction.user.id),
                discord_name=interaction.user.name,
                discord_display_name=getattr(interaction.user, "display_name", ""),
                url=str(self.url),
            )
            client.tell_opponent_soon(match, self.action)
            text = submission_text(match) if self.action == "result" else ""
            message = await interaction.followup.send(text, ephemeral=True, wait=True, **match_card(match))
            client.remember_card(interaction.user.id, match, message)
        except TournamentError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)


class TournamentMatchView(discord.ui.View):
    """Private card only: it carries the preset links."""

    def __init__(self, match: dict[str, object]) -> None:
        # As long as a tournament day: the buttons used to die after 15 minutes.
        super().__init__(timeout=12 * 3600)
        self.match = match
        blocked = bool(match.get("highlighted")) and not bool(match.get("admin_released"))
        ready = bool(match.get("player1_ready")) and bool(match.get("player2_ready"))
        self.party.disabled = not ready or blocked
        self.result.disabled = not bool(match.get("party_url"))
        you = match.get("you")
        if (you in (1, 2) and match.get(f"player{you}_ready")) or str(match.get("status")) in CLOSED:
            self.ready.disabled = True
        # Right away, also before both players are ready, so the host can prepare the party.
        if show_presets(match):
            for index, preset in enumerate(match.get("presets") or [], start=1):
                if preset:
                    self.add_item(discord.ui.Button(label=f"Game {index} preset", url=str(preset), emoji="🗺️"))

    @discord.ui.button(label="Ready", style=discord.ButtonStyle.success, emoji="✅")
    async def ready(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await interaction.response.defer(ephemeral=True)
        try:
            match = await asyncio.to_thread(
                client.tournament.post,
                "ready",
                match_id=str(self.match.get("match_id") or ""),
                discord_user_id=str(interaction.user.id),
                discord_name=interaction.user.name,
                discord_display_name=getattr(interaction.user, "display_name", ""),
            )
            client.tell_opponent_soon(match, "ready")
            message = await interaction.edit_original_response(content=None, **match_card(match))
            client.remember_card(interaction.user.id, match, message)
        except TournamentError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)

    @discord.ui.button(label="Vernieuwen", style=discord.ButtonStyle.secondary, emoji="🔄")
    async def refresh(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await interaction.response.defer(ephemeral=True)
        try:
            match = await asyncio.to_thread(
                client.tournament.match_for_user, interaction.user.id, interaction.user.name, getattr(interaction.user, "display_name", "")
            )
            if not match:
                await interaction.edit_original_response(content=NO_MATCH, embed=None, view=None)
                return
            message = await interaction.edit_original_response(content=None, **match_card(match))
            client.remember_card(interaction.user.id, match, message)
        except TournamentError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)

    @discord.ui.button(label="Partylink insturen", style=discord.ButtonStyle.primary, emoji="🎮")
    async def party(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await interaction.response.send_modal(
            TournamentUrlModal(str(self.match.get("match_id") or ""), "party", "GeoGuessr-partylink insturen")
        )

    @discord.ui.button(label="Uitslag insturen", style=discord.ButtonStyle.secondary, emoji="🏁")
    async def result(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await interaction.response.send_modal(
            TournamentUrlModal(str(self.match.get("match_id") or ""), "result", "GeoGuessr-uitslag insturen")
        )


def standings_embed(
    rows: list[dict[str, str]], page: int = 0, page_size: int = 10, page_url: str = PUBLIC_URL
) -> discord.Embed:
    start = page * page_size
    visible = rows[start : start + page_size]
    description = "\n".join(
        f"`{row['rank']:>2}` {flag(row['country'])} **{linked_player(row)}** — {display_number(row['points'])} pts"
        for row in visible
    )
    embed = discord.Embed(
        title="Lowlands League standings",
        description=description or "No standings available.",
        color=BLUE,
        url=page_url,
    )
    pages = max(1, math.ceil(len(rows) / page_size))
    embed.set_footer(text=f"Page {page + 1}/{pages} · Top 16 qualify for the playoffs")
    return embed


class StandingsView(discord.ui.View):
    def __init__(self, rows: list[dict[str, str]], page_url: str, page: int = 0) -> None:
        super().__init__(timeout=300)
        self.rows = rows
        self.page = page
        self.pages = max(1, math.ceil(len(rows) / 10))
        self.page_url = page_url
        self.update_buttons()

    def update_buttons(self) -> None:
        self.previous.disabled = self.page <= 0
        self.next.disabled = self.page >= self.pages - 1

    @discord.ui.button(label="Previous", emoji="◀️", style=discord.ButtonStyle.secondary)
    async def previous(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        self.page = max(0, self.page - 1)
        self.update_buttons()
        await interaction.response.edit_message(
            embed=standings_embed(self.rows, self.page, page_url=self.page_url), view=self
        )

    @discord.ui.button(label="Next", emoji="▶️", style=discord.ButtonStyle.primary)
    async def next(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        self.page = min(self.pages - 1, self.page + 1)
        self.update_buttons()
        await interaction.response.edit_message(
            embed=standings_embed(self.rows, self.page, page_url=self.page_url), view=self
        )


def player_embed(row: dict[str, str]) -> discord.Embed:
    embed = discord.Embed(
        title=f"{flag(row['country'])} {row['player']}",
        color=ORANGE,
        url=row.get("profile_url") or PUBLIC_URL,
    )
    embed.add_field(name="Position", value=f"#{row['rank']}")
    embed.add_field(name="League points", value=display_number(row["points"]))
    embed.add_field(name="Weeks played", value=row["weeks"] or "—")
    embed.add_field(name="Country", value=f"{flag(row['country'])} {row['country'] or 'Unknown'}")
    if row.get("avatar"):
        embed.set_thumbnail(url=row["avatar"])
    embed.set_footer(text="Click the player name to open their GeoGuessr profile")
    return embed


def week_embed(number: int, rows: list[dict[str, str]], page_url: str) -> discord.Embed:
    lines = []
    for row in rows:
        details = " — ".join(
            value for value in (row["map"], row["mode"], row["status"]) if value
        )
        label = f"Seed {row['number']}: {details}"
        lines.append(f"[{label}]({row['url']})" if row["url"] else label)
    embed = discord.Embed(
        title=f"Week {number}",
        description="\n".join(lines),
        color=BLUE,
        url=page_url,
    )
    deadline = next((row["deadline"] for row in rows if row["deadline"]), "")
    if deadline:
        embed.set_footer(text=f"Deadline: {deadline}")
    return embed


def commands_embed(page: int = 0, allow_admin: bool = False) -> discord.Embed:
    maximum_page = len(COMMAND_PAGES) - 1 if allow_admin else len(COMMAND_PAGES) - 2
    page = max(0, min(page, maximum_page))
    page_title, sections = COMMAND_PAGES[page]
    embed = discord.Embed(
        title=f"GeoNederland bot · {page_title}",
        description="Kies hieronder een categorie. Commando's werken met `/` en `!`; Engelse tournamentaliassen blijven ook beschikbaar.",
        color=BLUE,
        url=PUBLIC_URL,
    )
    for title, commands in sections:
        embed.add_field(
            name=title,
            value="\n".join(
                f"`{slash}` — {description}"
                for slash, _prefix, description in commands
            ),
            inline=False,
        )
    category_count = len(COMMAND_PAGES) if allow_admin else len(COMMAND_PAGES) - 1
    footer = f"Categorie {page + 1}/{category_count}"
    if allow_admin:
        footer += " · Beheercommando's zijn alleen voor serverbeheerders"
    embed.set_footer(text=footer)
    return embed


class CommandCategorySelect(discord.ui.Select):
    def __init__(self, page: int = 0, allow_admin: bool = False) -> None:
        self.allow_admin = allow_admin
        visible_pages = COMMAND_PAGES if allow_admin else COMMAND_PAGES[:-1]
        options = [
            discord.SelectOption(label=title, value=str(index), default=index == page)
            for index, (title, _sections) in enumerate(visible_pages)
        ]
        super().__init__(placeholder="Kies een commandocategorie", options=options)

    async def callback(self, interaction: discord.Interaction) -> None:
        page = int(self.values[0])
        await interaction.response.edit_message(
            embed=commands_embed(page, self.allow_admin),
            view=CommandsView(page, self.allow_admin),
        )


class CommandsView(discord.ui.View):
    def __init__(self, page: int = 0, allow_admin: bool = False) -> None:
        super().__init__(timeout=300)
        self.add_item(CommandCategorySelect(page, allow_admin))


def admin_config_embed(config: AdminConfig) -> discord.Embed:
    channel = f"<#{config.announcement_channel_id}>" if config.announcement_channel_id else "Not configured"
    role = f"<@&{config.reminder_role_id}>" if config.reminder_role_id else "Not configured"
    embed = discord.Embed(
        title="Lowlands League admin configuration",
        description="These settings are shared by the live bot and every GitHub reminder run.",
        color=BLUE if config.reminders_enabled else ORANGE,
    )
    embed.add_field(name="Announcement channel", value=channel, inline=False)
    embed.add_field(name="Friday reminder role", value=role, inline=False)
    embed.add_field(name="Automatic reminders", value="Enabled" if config.reminders_enabled else "Disabled")
    embed.add_field(
        name="Schedule",
        value=(
            f"Monday {config.monday_time}\nFriday {config.friday_time}\n"
            f"Sunday {config.sunday_time}\n{config.timezone}"
        ),
    )
    embed.set_footer(text="Only server administrators can change these settings")
    return embed


async def config_channel(guild: discord.Guild, create: bool = False) -> discord.TextChannel | None:
    channel = discord.utils.get(guild.text_channels, name=CONFIG_CHANNEL_NAME)
    if channel or not create:
        return channel
    me = guild.me
    overwrites = {guild.default_role: discord.PermissionOverwrite(view_channel=False)}
    if me:
        overwrites[me] = discord.PermissionOverwrite(
            view_channel=True, send_messages=True, read_message_history=True, manage_channels=True
        )
    return await guild.create_text_channel(
        CONFIG_CHANNEL_NAME,
        topic=encode_topic(AdminConfig()),
        overwrites=overwrites,
        reason="Persistent Lowlands League bot configuration",
    )


async def read_admin_config(guild: discord.Guild) -> AdminConfig:
    channel = await config_channel(guild)
    return decode_topic(channel.topic) if channel else AdminConfig()


async def write_admin_config(guild: discord.Guild, config: AdminConfig) -> None:
    channel = await config_channel(guild, create=True)
    if channel is None:
        raise RuntimeError("Could not create the configuration channel")
    await channel.edit(topic=encode_topic(config), reason="Lowlands League admin command")


def is_admin(member: discord.Member | discord.User) -> bool:
    return isinstance(member, discord.Member) and member.guild_permissions.administrator


async def send_test_reminder(guild: discord.Guild, config: AdminConfig) -> discord.TextChannel:
    if not config.announcement_channel_id:
        raise ValueError("Set an announcement channel first.")
    channel = guild.get_channel(int(config.announcement_channel_id))
    if not isinstance(channel, discord.TextChannel):
        raise ValueError("The configured announcement channel no longer exists.")
    await channel.send(
        "**Lowlands League reminder system test**\n"
        "The central admin configuration is working. No players or roles were mentioned.",
        allowed_mentions=discord.AllowedMentions.none(),
    )
    return channel


def stats_embed(row: dict[str, object]) -> discord.Embed:
    weekly = [str(value) for value in row["weekly"]]
    played = [pretty_stat(value) for value in weekly if value]
    embed = discord.Embed(
        title=f"{flag(str(row['country']))}  #{row['rank']}  {row['player']}",
        description=(
            f"**Weekly form**  `{sparkline(weekly)}`\n"
            + (" · ".join(played) if played else "No weekly scores yet")
        ),
        color=ORANGE,
        url=str(row.get("profile_url") or PUBLIC_URL),
    )
    embed.add_field(name="League points", value=pretty_stat(str(row["points"])))
    embed.add_field(name="Average / week", value=pretty_stat(str(row["average"])))
    embed.add_field(name="Best mode", value=pretty_stat(str(row["best_mode"])))
    embed.add_field(name="Best week", value=pretty_stat(str(row["best_week"])))
    embed.add_field(name="Worst week", value=pretty_stat(str(row["worst_week"])))
    embed.add_field(name="Consistency", value=pretty_stat(str(row["consistency"])))
    embed.add_field(name="Cutoff gap", value=pretty_stat(str(row["cutoff_gap"])))
    embed.add_field(name="Top-16 streak", value=pretty_stat(str(row["streak"])))
    embed.add_field(name="Last three", value=pretty_stat(str(row["last_three"])), inline=False)
    if row.get("avatar"):
        embed.set_thumbnail(url=str(row["avatar"]))
    embed.set_footer(text=f"{row['country']} · {row['status']} · Click the title for the GeoGuessr profile")
    return embed


def compare_embed(left: dict[str, object], right: dict[str, object], page_url: str = PUBLIC_URL) -> discord.Embed:
    def card(row: dict[str, object]) -> str:
        return (
            f"[Open GeoGuessr profile]({row['profile_url']})\n" if row.get("profile_url") else ""
        ) + (
            f"Position: **#{row['rank']}**\n"
            f"Points: **{pretty_stat(str(row['points']))}**\n"
            f"Average: **{pretty_stat(str(row['average']))}**\n"
            f"Best mode: **{row['best_mode']}**\n"
            f"Form: `{sparkline([str(value) for value in row['weekly']])}`"
        )

    embed = discord.Embed(
        title=f"{flag(str(left['country']))} {left['player']}  vs  {flag(str(right['country']))} {right['player']}",
        description="Head-to-head based on the latest public statistics.",
        color=YELLOW,
        url=page_url,
    )
    embed.add_field(name=str(left["player"]), value=card(left), inline=True)
    embed.add_field(name=str(right["player"]), value=card(right), inline=True)
    return embed


def cutoff_embed(rows: list[dict[str, str]], page_url: str = PUBLIC_URL) -> discord.Embed:
    qualified = rows[15] if len(rows) >= 16 else None
    chasing = rows[16] if len(rows) >= 17 else None
    description = "The top 16 qualify. Seeds 9–16 enter Round 1, seeds 5–8 enter Round 2, and seeds 1–4 enter the quarterfinals."
    embed = discord.Embed(title="Playoff cutoff", description=description, color=YELLOW, url=page_url)
    if qualified:
        embed.add_field(
            name="#16 · Currently qualified",
            value=f"{flag(qualified['country'])} **{linked_player(qualified)}**\n{display_number(qualified['points'])} pts",
        )
    if chasing:
        gap = max(0, int(stat_value(qualified["points"]) - stat_value(chasing["points"]))) if qualified else 0
        embed.add_field(
            name="#17 · First outside",
            value=f"{flag(chasing['country'])} **{linked_player(chasing)}**\n{display_number(chasing['points'])} pts\nGap: {gap} pts",
        )
    return embed


def mode_embed(mode: str, rows: list[dict[str, str]], page_url: str = PUBLIC_URL) -> discord.Embed:
    key = mode.casefold()
    label = "Moving" if key == "moving" else key.upper()
    lines = [
        f"`{index}` {flag(row['country'])} **{linked_player(row)}** — {display_number(row[key])} pts"
        for index, row in enumerate(rows[:5], start=1)
    ]
    return discord.Embed(
        title=f"{label} leaderboard",
        description="\n".join(lines) or "No mode scores available.",
        color=BLUE,
        url=page_url,
    )


def form_embed(rows: list[dict[str, object]], page_url: str) -> discord.Embed:
    ranked = sorted(rows, key=recent_score, reverse=True)[:5]
    lines = [
        f"`{index}` {flag(str(row['country']))} **{linked_player(row)}** — "
        f"{display_number(str(recent_score(row)))} avg · `{sparkline(recent_weekly(row))}`"
        for index, row in enumerate(ranked, 1)
    ]
    embed = discord.Embed(
        title="Hottest recent form",
        description="\n".join(lines) or "No recent results available.",
        color=ORANGE,
        url=page_url,
    )
    embed.set_footer(text="Ranked by average score over each player's last three played weeks")
    return embed


def country_embed(code: str, rows: list[dict[str, str]], page_url: str) -> discord.Embed:
    selected = [row for row in rows if country_code(row["country"]) == code]
    lines = [
        f"`{index}` **{linked_player(row)}** — {display_number(row['points'])} pts"
        for index, row in enumerate(selected, 1)
    ]
    names = {"nl": "Netherlands", "be": "Belgium", "lu": "Luxembourg"}
    total = sum(stat_value(row["points"]) for row in selected)
    embed = discord.Embed(
        title=f"{flag(code)} {names.get(code, code.upper())} leaderboard",
        description="\n".join(lines) or "No players found.",
        color=BLUE,
        url=page_url,
    )
    embed.set_footer(text=f"{len(selected)} players · {display_number(str(total))} combined league points")
    return embed


def random_match_embed(left: dict[str, object], right: dict[str, object], page_url: str) -> discord.Embed:
    def card(row: dict[str, object]) -> str:
        return (
            f"{flag(str(row['country']))} **{linked_player(row)}**\n"
            f"Position **#{row['rank']}**\n"
            f"League points **{pretty_stat(str(row['points']))}**\n"
            f"Recent form `{sparkline(recent_weekly(row))}`"
        )

    gap = abs(stat_value(str(left["points"])) - stat_value(str(right["points"])))
    embed = discord.Embed(
        title="Random Lowlands matchup",
        description="A potential head-to-head generated from the current league field.",
        color=YELLOW,
        url=page_url,
    )
    embed.add_field(name=str(left["player"]), value=card(left), inline=True)
    embed.add_field(name="VS", value="⚔️", inline=True)
    embed.add_field(name=str(right["player"]), value=card(right), inline=True)
    embed.set_footer(text=f"Current league-points gap: {display_number(str(gap))}")
    return embed


def weekly_pairs(row: dict[str, object]) -> list[tuple[int, float]]:
    return [
        (index, stat_value(str(value)))
        for index, value in enumerate(row.get("weekly", []), 1)
        if str(value or "").strip()
    ]


def movers_embed(rows: list[dict[str, object]], page_url: str) -> discord.Embed:
    changes = []
    for row in rows:
        weeks = weekly_pairs(row)
        if len(weeks) >= 2:
            changes.append((weeks[-1][1] - weeks[-2][1], row, weeks[-2][0], weeks[-1][0]))
    risers = sorted(changes, key=lambda item: item[0], reverse=True)[:3]
    fallers = sorted(changes, key=lambda item: item[0])[:3]
    def lines(items: list[tuple[float, dict[str, object], int, int]]) -> str:
        return "\n".join(
            f"{flag(str(row['country']))} **{linked_player(row)}** · {delta:+,.0f} pts"
            for delta, row, _, _ in items
        ) or "Not enough completed weeks yet."
    embed = discord.Embed(title="Weekly movers", description="Change versus each player's previous played week.", color=ORANGE, url=page_url)
    embed.add_field(name="Rising", value=lines(risers), inline=True)
    embed.add_field(name="Falling", value=lines(fallers), inline=True)
    return embed


def battle_embed(rows: list[dict[str, str]], page_url: str) -> discord.Embed:
    candidates = rows[max(0, 11):min(len(rows), 20)]
    pairs = list(zip(candidates, candidates[1:]))
    if not pairs:
        return discord.Embed(title="Closest cutoff battle", description="Not enough standings data.", color=YELLOW)
    left, right = min(pairs, key=lambda pair: abs(stat_value(pair[0]["points"]) - stat_value(pair[1]["points"])))
    gap = abs(stat_value(left["points"]) - stat_value(right["points"]))
    embed = discord.Embed(title="Closest battle around the cutoff", description="The tightest adjacent points gap from positions 12–20.", color=YELLOW, url=page_url)
    embed.add_field(name=f"#{left['rank']} {left['player']}", value=f"{flag(left['country'])} {display_number(left['points'])} pts")
    embed.add_field(name=f"#{right['rank']} {right['player']}", value=f"{flag(right['country'])} {display_number(right['points'])} pts")
    embed.set_footer(text=f"Gap: {display_number(str(gap))} points")
    return embed


def nations_embed(rows: list[dict[str, str]], page_url: str) -> discord.Embed:
    names = {"nl": "Netherlands", "be": "Belgium", "lu": "Luxembourg"}
    results = []
    for code, name in names.items():
        players = [row for row in rows if country_code(row["country"]) == code]
        top = sorted((stat_value(row["points"]) for row in players), reverse=True)[:5]
        results.append((sum(top), code, name, len(players), len(top)))
    results.sort(reverse=True)
    lines = [
        f"`{index}` {flag(code)} **{name}** — {display_number(str(total))} pts · {count} players"
        for index, (total, code, name, count, _) in enumerate(results, 1)
    ]
    embed = discord.Embed(title="Benelux Nations Cup", description="\n".join(lines), color=BLUE, url=page_url)
    embed.set_footer(text="Fair score: combined league points of each country's best five players")
    return embed


def latest_week(rows: list[dict[str, object]]) -> int:
    return max((week for row in rows for week, _ in weekly_pairs(row)), default=0)


def recap_embed(rows: list[dict[str, object]], page_url: str) -> discord.Embed:
    week = latest_week(rows)
    ranked = sorted(
        [(stat_value(str(row.get("weekly", [""] * 10)[week - 1])), row) for row in rows if week and str(row.get("weekly", [""] * 10)[week - 1]).strip()],
        reverse=True,
        key=lambda item: item[0],
    )
    podium = "\n".join(
        f"`{index}` {flag(str(row['country']))} **{linked_player(row)}** — {display_number(str(score))} pts"
        for index, (score, row) in enumerate(ranked[:3], 1)
    )
    embed = discord.Embed(title=f"Week {week} recap" if week else "Weekly recap", description=podium or "No completed weekly results yet.", color=ORANGE, url=page_url)
    if ranked:
        countries: dict[str, float] = {}
        for score, row in ranked:
            code = country_code(str(row["country"]))
            countries[code] = countries.get(code, 0) + score
        nation = max(countries, key=countries.get)
        embed.add_field(name="Winning nation", value=f"{flag(nation)} {nation.upper()} · {display_number(str(countries[nation]))} combined pts")
        embed.add_field(name="Players recorded", value=str(len(ranked)))
    return embed


def prediction_embed(left: dict[str, object], right: dict[str, object], page_url: str) -> discord.Embed:
    def power(row: dict[str, object]) -> float:
        return stat_value(str(row.get("points"))) * 0.55 + recent_score(row) * 0.45
    lp, rp = power(left), power(right)
    probability = 50.0 if lp + rp <= 0 else lp / (lp + rp) * 100
    favorite, chance = (left, probability) if probability >= 50 else (right, 100 - probability)
    embed = discord.Embed(title=f"{left['player']} vs {right['player']}", description=f"Statistical favorite: **{favorite['player']}** · **{chance:.0f}%**", color=YELLOW, url=page_url)
    embed.add_field(name=str(left["player"]), value=f"{flag(str(left['country']))} {probability:.0f}%\nForm `{sparkline(recent_weekly(left))}`")
    embed.add_field(name=str(right["player"]), value=f"{flag(str(right['country']))} {100-probability:.0f}%\nForm `{sparkline(recent_weekly(right))}`")
    embed.set_footer(text="Model: 55% league points, 45% recent three-week average · entertainment only")
    return embed


def achievements_embed(
    rows: list[dict[str, object]],
    standings: list[dict[str, str]],
    insights: dict[str, dict[str, str]],
    page_url: str,
) -> discord.Embed:
    active = [row for row in rows if str(row.get("status") or "").casefold() != "disqualified"]
    embed = discord.Embed(title="Season achievement cards", color=ORANGE, url=page_url)
    if not active:
        embed.description = "No player statistics available."
        return embed
    leader = standings[0] if standings else max(active, key=lambda row: stat_value(str(row.get("points"))))
    form = max(active, key=recent_score)
    nmpz = max(standings, key=lambda row: stat_value(str(row.get("nmpz")))) if standings else None
    five = insights.get("most 5ks", {})
    five_row = next((row for row in standings if str(row.get("player", "")).casefold() == str(five.get("player", "")).casefold()), None)
    embed.add_field(name="League leader", value=f"{flag(str(leader['country']))} **{linked_player(leader)}**\n{pretty_stat(str(leader['points']))} pts")
    embed.add_field(name="5K machine", value=f"**{linked_player(five_row) if five_row else five.get('player')}**\n{pretty_stat(five.get('value', ''))} 5Ks" if five.get("player") else "Not available in Insights")
    embed.add_field(name="\u200b", value="\u200b", inline=False)
    embed.add_field(name="Form player", value=f"{flag(str(form['country']))} **{linked_player(form)}**\n{display_number(str(recent_score(form)))} recent avg")
    embed.add_field(name="NMPZ specialist", value=(f"{flag(str(nmpz['country']))} **{linked_player(nmpz)}**\n{pretty_stat(str(nmpz.get('nmpz')))} pts" if nmpz else "Not available"))
    embed.set_footer(text="Live sources: Standings, Player Stats and Season Insights")
    return embed


def milestones_embed(rows: list[dict[str, object]], page_url: str) -> discord.Embed:
    played = [(score, week, row) for row in rows for week, score in weekly_pairs(row)]
    embed = discord.Embed(title="League records & milestones", color=BLUE, url=page_url)
    if played:
        score, week, row = max(played, key=lambda item: item[0])
        embed.add_field(name="Best weekly score", value=f"**{linked_player(row)}** · {display_number(str(score))} · Week {week}", inline=False)
    perfect = [row for row in rows if stat_value(str(row.get("fives"))) > 0]
    embed.add_field(name="Players with a recorded 5K", value=str(len(perfect)))
    embed.add_field(name="Weeks completed", value=str(latest_week(rows)))
    embed.add_field(name="Active statistical profiles", value=str(len(rows)))
    return embed


async def link_channel(guild: discord.Guild, create: bool = False) -> discord.TextChannel | None:
    return await config_channel(guild, create=create)


async def linked_player_name(guild: discord.Guild, user_id: int) -> str:
    channel = await link_channel(guild)
    if not channel:
        return ""
    marker = f"{LINK_PREFIX}{user_id}:"
    async for message in channel.history(limit=500):
        if message.content.startswith(marker):
            try:
                return base64.urlsafe_b64decode(message.content[len(marker):] + "===").decode()
            except (ValueError, UnicodeDecodeError):
                return ""
    return ""


async def save_player_link(guild: discord.Guild, user_id: int, player: str) -> None:
    channel = await link_channel(guild, create=True)
    if not channel:
        raise RuntimeError("Could not create the private player-link registry.")
    token = base64.urlsafe_b64encode(player.encode()).decode().rstrip("=")
    await channel.send(f"{LINK_PREFIX}{user_id}:{token}")


async def resolved_member_player(guild: discord.Guild, member: discord.Member | discord.User) -> dict[str, object] | None:
    linked = await linked_player_name(guild, member.id)
    if linked:
        return await asyncio.to_thread(client.sheet.player_stats, linked)
    for name in (getattr(member, "display_name", ""), getattr(member, "global_name", ""), member.name):
        if name:
            row = await asyncio.to_thread(client.sheet.player_stats, name)
            if row:
                return row
    return None


async def handle_prefix_command(message: discord.Message) -> None:
    command, _, argument = message.content[1:].strip().partition(" ")
    command = command.casefold()
    argument = argument.strip()
    command = {
        "inschrijven": "register",
        "inchecken": "checkin",
        "uitschrijven": "unregister",
        "mijnwedstrijd": "mymatch",
        "schema": "bracket",
        "regels": "rules",
        "reglement": "rules",
        "wedstrijdvrijgeven": "releasematch",
        "wedstrijduitlichten": "highlightmatch",
        "uitslagbevestigen": "resolvematch",
        "uitslagen": "results",
        "toernooimeldingen": "tournamentannouncements",
    }.get(command, command)
    if not LEAGUE_ENABLED and command in LEAGUE_COMMANDS:
        await message.reply(LEAGUE_BREAK, mention_author=False)
        return

    try:
        if command == "ping":
            await message.reply(
                f"Online — {round(client.latency * 1000)} ms",
                mention_author=False,
            )
        elif command == "standings":
            async with message.channel.typing():
                rows, page_url = await asyncio.gather(
                    asyncio.to_thread(client.sheet.standings),
                    asyncio.to_thread(client.sheet.tab_url, "Standings"),
                )
            await message.reply(
                embed=standings_embed(rows, page_url=page_url),
                view=StandingsView(rows, page_url), mention_author=False,
            )
        elif command == "player":
            if not argument:
                await message.reply("Usage: `!player <name>`", mention_author=False)
                return
            async with message.channel.typing():
                row = await asyncio.to_thread(client.sheet.player, argument)
            if not row:
                await message.reply(
                    "No unique player match was found.", mention_author=False
                )
                return
            row = await asyncio.to_thread(enrich_profile, row)
            await message.reply(embed=player_embed(row), mention_author=False)
        elif command == "week":
            if not argument.isdigit() or not 1 <= int(argument) <= 10:
                await message.reply("Usage: `!week <1-10>`", mention_author=False)
                return
            number = int(argument)
            async with message.channel.typing():
                rows = await asyncio.to_thread(client.sheet.week, number)
            if not rows:
                await message.reply(
                    f"No challenges are available for Week {number}.",
                    mention_author=False,
                )
                return
            page_url = await asyncio.to_thread(client.sheet.tab_url, f"Week {number}")
            await message.reply(embed=week_embed(number, rows, page_url), mention_author=False)
        elif command in {"commands", "help"}:
            admin = is_admin(message.author)
            await message.reply(
                embed=commands_embed(allow_admin=admin),
                view=CommandsView(allow_admin=admin),
                mention_author=False,
            )
        elif command == "stats":
            if not argument:
                await message.reply("Usage: `!stats <name>`", mention_author=False)
                return
            row = await asyncio.to_thread(client.sheet.player_stats, argument)
            if not row:
                await message.reply("No unique player match was found.", mention_author=False)
                return
            row = await asyncio.to_thread(enrich_profile, row)
            await message.reply(embed=stats_embed(row), mention_author=False)
        elif command == "compare":
            names = [name.strip() for name in argument.split("|", 1)]
            if len(names) != 2 or not all(names):
                await message.reply(
                    "Usage: `!compare <player 1> | <player 2>`", mention_author=False
                )
                return
            left, right = await asyncio.gather(
                asyncio.to_thread(client.sheet.player_stats, names[0]),
                asyncio.to_thread(client.sheet.player_stats, names[1]),
            )
            if not left or not right:
                await message.reply(
                    "One or both player names were not a unique match.",
                    mention_author=False,
                )
                return
            left, right = await asyncio.gather(
                asyncio.to_thread(enrich_profile, left),
                asyncio.to_thread(enrich_profile, right),
            )
            page_url = await asyncio.to_thread(client.sheet.tab_url, "Player Stats")
            await message.reply(embed=compare_embed(left, right, page_url), mention_author=False)
        elif command == "cutoff":
            rows, page_url = await asyncio.gather(
                asyncio.to_thread(client.sheet.standings),
                asyncio.to_thread(client.sheet.tab_url, "Standings"),
            )
            await message.reply(embed=cutoff_embed(rows, page_url), mention_author=False)
        elif command == "mode":
            mode = argument.casefold()
            if mode not in {"moving", "nm", "nmpz"}:
                await message.reply(
                    "Usage: `!mode <Moving|NM|NMPZ>`", mention_author=False
                )
                return
            rows = await asyncio.to_thread(client.sheet.mode_leaderboard, mode)
            page_url = await asyncio.to_thread(client.sheet.tab_url, "Player Stats")
            await message.reply(embed=mode_embed(mode, rows, page_url), mention_author=False)
        elif command == "form":
            rows, page_url = await asyncio.gather(
                asyncio.to_thread(client.sheet.all_player_stats),
                asyncio.to_thread(client.sheet.tab_url, "Player Stats"),
            )
            await message.reply(embed=form_embed(rows, page_url), mention_author=False)
        elif command == "country":
            code = country_code(argument)
            if code not in {"nl", "be", "lu"}:
                await message.reply("Usage: `!country <NL|BE|LU>`", mention_author=False)
                return
            rows, page_url = await asyncio.gather(
                asyncio.to_thread(client.sheet.standings),
                asyncio.to_thread(client.sheet.tab_url, "Standings"),
            )
            await message.reply(embed=country_embed(code, rows, page_url), mention_author=False)
        elif command in {"randommatch", "matchup"}:
            rows, page_url = await asyncio.gather(
                asyncio.to_thread(client.sheet.all_player_stats),
                asyncio.to_thread(client.sheet.tab_url, "Player Stats"),
            )
            active = [row for row in rows if str(row.get("status") or "").casefold() != "disqualified"]
            if len(active) < 2:
                await message.reply("Not enough active players are available.", mention_author=False)
                return
            left, right = secrets.SystemRandom().sample(active, 2)
            await message.reply(embed=random_match_embed(left, right, page_url), mention_author=False)
        elif command == "linkplayer":
            if not argument:
                await message.reply("Usage: `!linkplayer <player name>`", mention_author=False)
                return
            row = await asyncio.to_thread(client.sheet.player_stats, argument)
            if not row:
                await message.reply("No unique player match was found.", mention_author=False)
                return
            await save_player_link(message.guild, message.author.id, str(row["player"]))
            await message.reply(f"Your Discord account is now linked to **{row['player']}**.", mention_author=False)
        elif command == "whoami":
            row = await resolved_member_player(message.guild, message.author)
            if not row:
                await message.reply("I could not match you yet. Use `!linkplayer <player name>` once.", mention_author=False)
                return
            row = await asyncio.to_thread(enrich_profile, row)
            await message.reply(embed=stats_embed(row), mention_author=False)
        elif command in {"movers", "battle", "nations", "recap", "achievements", "milestones"}:
            stats_rows, standings_rows, insights, page_url = await asyncio.gather(
                asyncio.to_thread(client.sheet.all_player_stats),
                asyncio.to_thread(client.sheet.standings),
                asyncio.to_thread(client.sheet.season_insights),
                asyncio.to_thread(client.sheet.tab_url, "Player Stats"),
            )
            builders = {
                "movers": lambda: movers_embed(stats_rows, page_url),
                "battle": lambda: battle_embed(standings_rows, page_url),
                "nations": lambda: nations_embed(standings_rows, page_url),
                "recap": lambda: recap_embed(stats_rows, page_url),
                "achievements": lambda: achievements_embed(stats_rows, standings_rows, insights, page_url),
                "milestones": lambda: milestones_embed(stats_rows, page_url),
            }
            await message.reply(embed=builders[command](), mention_author=False)
        elif command in {"predict", "prediction"}:
            names = [name.strip() for name in argument.split("|", 1)]
            if len(names) != 2 or not all(names):
                await message.reply("Usage: `!predict <player 1> | <player 2>`", mention_author=False)
                return
            left, right = await asyncio.gather(
                asyncio.to_thread(client.sheet.player_stats, names[0]),
                asyncio.to_thread(client.sheet.player_stats, names[1]),
            )
            if not left or not right:
                await message.reply("One or both player names were not a unique match.", mention_author=False)
                return
            page_url = await asyncio.to_thread(client.sheet.tab_url, "Player Stats")
            await message.reply(embed=prediction_embed(left, right, page_url), mention_author=False)
        elif command == "register":
            parts = [part.strip() for part in argument.split("|")]
            if len(parts) != 3 or not all(parts):
                await message.reply("Usage: `!register <player name> | <GeoGuessr profile URL> | <country code, e.g. NL>`", mention_author=False)
                return
            player = await asyncio.to_thread(
                client.tournament.post, "register", player=parts[0], geoguessr_profile=parts[1], country=parts[2],
                discord_user_id=str(message.author.id), discord_name=message.author.name,
                discord_display_name=message.author.display_name,
            )
            await message.reply(embed=tournament_registration_embed(player, "register"), mention_author=False)
            client.update_role_soon(message.author.id, player)
            await send_registration_dm(message.author, player)
        elif command in {"checkin", "unregister"}:
            player = await asyncio.to_thread(
                client.tournament.post, command, discord_user_id=str(message.author.id),
                discord_name=message.author.name, discord_display_name=message.author.display_name,
            )
            await message.reply(embed=tournament_registration_embed(player, command), mention_author=False)
            if command == "unregister":
                client.update_role_soon(message.author.id, player)
        elif command == "mymatch":
            if message.guild is not None:
                # The long public card filled the channel and could not show the presets.
                await message.reply(USE_SLASH, mention_author=False, delete_after=60)
                return
            match = await asyncio.to_thread(client.tournament.match_for_user, message.author.id, message.author.name, message.author.display_name)
            if not match:
                await message.reply(NO_MATCH, mention_author=False)
                return
            client.remember_card(message.author.id, match, await message.reply(mention_author=False, **match_card(match)))
        elif command == "bracket":
            payload = await asyncio.to_thread(client.tournament.bracket)
            if is_hidden(payload.get("config")):
                await message.reply(NOT_PUBLIC, mention_author=False)
                return
            await message.reply(embed=tournament_bracket_embed(payload), mention_author=False)
        elif command == "results":
            payload = await asyncio.to_thread(client.tournament.bracket)
            if is_hidden(payload.get("config")):
                await message.reply(NOT_PUBLIC, mention_author=False)
                return
            name = str((payload.get("config") or {}).get("Tournament Name") or "")
            await message.reply(results_text(payload.get("matches") or [], name), mention_author=False,
                                allowed_mentions=discord.AllowedMentions.none())
        elif command == "syncroles":
            if not is_admin(message.author):
                await message.reply("This command is only available to server administrators.", mention_author=False)
                return
            try:
                result = await sync_tournament_roles(message.guild, client.tournament)
            except discord.Forbidden:
                await message.reply("I may not manage roles. Give the bot **Manage Roles** and put its role above the tournament role.", mention_author=False)
                return
            await message.reply(result.text(), mention_author=False, allowed_mentions=discord.AllowedMentions.none())
        elif command == "tournamentannouncements":
            if not is_admin(message.author):
                await message.reply("This command is only available to server administrators.", mention_author=False)
                return
            choice = ANNOUNCEMENT_WORDS.get(argument.casefold())
            if choice is None:
                await message.reply("Usage: `!tournamentannouncements <on|results|off>`", mention_author=False)
                return
            config = await read_admin_config(message.guild)
            set_announcement_mode(config, choice)
            await write_admin_config(message.guild, config)
            await message.reply(announcement_mode_text(config), mention_author=False)
        elif command == "setstatus":
            if not is_admin(message.author):
                await message.reply("This command is only available to server administrators.", mention_author=False)
                return
            config = await read_admin_config(message.guild)
            if not argument:
                current = f"{STATUS_LABELS.get(config.status_type, 'Playing')} **{config.status_text or PRESENCE}**"
                await message.reply(
                    f"Current status: {current}\nChange it: `!setstatus <text>` or `!setstatus watching <text>` "
                    "(playing · watching · listening · competing). Back to the default: `!setstatus reset`.",
                    mention_author=False,
                )
                return
            if argument.strip().casefold() in {"reset", "default", "standaard"}:
                config.status_text, config.status_type = "", "playing"
            else:
                config.status_type, config.status_text = parse_status(argument)
            await write_admin_config(message.guild, config)
            await client.apply_status()
            await message.reply(
                f"Status set: {STATUS_LABELS.get(config.status_type, 'Playing')} **{config.status_text or PRESENCE}**",
                mention_author=False, allowed_mentions=discord.AllowedMentions.none(),
            )
        elif command == "rules":
            payload = await asyncio.to_thread(client.tournament.bracket)
            await message.reply(embed=tournament_rules_embed(payload), mention_author=False)
        elif command in {"releasematch", "highlightmatch", "resolvematch"}:
            if not is_admin(message.author):
                await message.reply("This command is only available to server administrators.", mention_author=False)
                return
            parts = argument.split()
            if command == "releasematch":
                if len(parts) != 1:
                    await message.reply("Usage: `!releasematch <match-id>`", mention_author=False)
                    return
                match = await asyncio.to_thread(client.tournament.post, "release", match_id=parts[0], actor=str(message.author.id))
            elif command == "highlightmatch":
                if len(parts) != 2 or parts[1].casefold() not in {"on", "off"}:
                    await message.reply("Usage: `!highlightmatch <match-id> <on|off>`", mention_author=False)
                    return
                match = await asyncio.to_thread(client.tournament.post, "highlight", match_id=parts[0], actor=str(message.author.id), highlighted=parts[1].casefold() == "on")
            else:
                if len(parts) < 3:
                    await message.reply("Usage: `!resolvematch <match-id> <winner> <score>`", mention_author=False)
                    return
                match_id, score = parts[0], parts[-1]
                winner = " ".join(parts[1:-1])
                match = await asyncio.to_thread(client.tournament.post, "resolve", match_id=match_id, actor=str(message.author.id), winner=winner, score=score)
            await message.reply(embed=tournament_match_embed(match, private=False), mention_author=False)
        elif command in {"adminconfig", "setupreminders", "setannouncement", "setreminderrole", "reminders", "testreminder"}:
            if not is_admin(message.author):
                await message.reply("This command is only available to server administrators.", mention_author=False)
                return
            config = await read_admin_config(message.guild)
            if command == "adminconfig":
                await message.reply(embed=admin_config_embed(config), mention_author=False)
            elif command == "setupreminders":
                if not message.channel_mentions or not message.role_mentions:
                    await message.reply("Usage: `!setupreminders #channel @role`", mention_author=False)
                    return
                config.announcement_channel_id = str(message.channel_mentions[0].id)
                config.reminder_role_id = str(message.role_mentions[0].id)
                await write_admin_config(message.guild, config)
                await message.reply(
                    f"Central reminder configuration saved: {message.channel_mentions[0].mention} · {message.role_mentions[0].mention}.",
                    mention_author=False,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            elif command == "setannouncement":
                if not message.channel_mentions:
                    await message.reply("Usage: `!setannouncement #channel`", mention_author=False)
                    return
                config.announcement_channel_id = str(message.channel_mentions[0].id)
                await write_admin_config(message.guild, config)
                await message.reply(f"Announcement channel set to {message.channel_mentions[0].mention}.", mention_author=False)
            elif command == "setreminderrole":
                if not message.role_mentions:
                    await message.reply("Usage: `!setreminderrole @role`", mention_author=False)
                    return
                config.reminder_role_id = str(message.role_mentions[0].id)
                await write_admin_config(message.guild, config)
                await message.reply(f"Friday reminder role set to {message.role_mentions[0].mention}.", mention_author=False)
            elif command == "reminders":
                state = argument.casefold()
                if state not in {"on", "off"}:
                    await message.reply("Usage: `!reminders <on|off>`", mention_author=False)
                    return
                config.reminders_enabled = state == "on"
                await write_admin_config(message.guild, config)
                await message.reply(f"Automatic reminders are now **{'enabled' if config.reminders_enabled else 'disabled'}**.", mention_author=False)
            else:
                channel = await send_test_reminder(message.guild, config)
                await message.reply(f"Mention-free test sent to {channel.mention}.", mention_author=False)
    except SheetError:
        logging.exception("Sheet prefix command failed")
        await message.reply(
            "The public results could not be loaded right now. Please try again shortly.",
            mention_author=False,
        )
    except TournamentError as exc:
        logging.exception("Tournament prefix command failed")
        await message.reply(str(exc), mention_author=False)
    except (discord.Forbidden, discord.HTTPException, ValueError, RuntimeError) as exc:
        logging.exception("Admin prefix command failed")
        await message.reply(f"Admin configuration failed: {exc}", mention_author=False)


async def sheet_failure(interaction: discord.Interaction, error: Exception) -> None:
    logging.exception("Sheet command failed", exc_info=error)
    message = "The public results could not be loaded right now. Please try again shortly."
    if interaction.response.is_done():
        await interaction.followup.send(message, ephemeral=True)
    else:
        await interaction.response.send_message(message, ephemeral=True)


async def tournament_failure(interaction: discord.Interaction, error: Exception) -> None:
    logging.exception("Tournament command failed", exc_info=error)
    if interaction.response.is_done():
        await interaction.followup.send(str(error), ephemeral=True)
    else:
        await interaction.response.send_message(str(error), ephemeral=True)


@client.tree.command(name="ping", description="Check whether the Lowlands League bot is online")
async def ping(interaction: discord.Interaction) -> None:
    await interaction.response.send_message(f"Online — {round(client.latency * 1000)} ms", ephemeral=True)


@client.tree.command(name="standings", description="Show the current Lowlands League standings")
async def standings(interaction: discord.Interaction) -> None:
    await interaction.response.defer()
    try:
        rows, page_url = await asyncio.gather(
            asyncio.to_thread(client.sheet.standings),
            asyncio.to_thread(client.sheet.tab_url, "Standings"),
        )
        await interaction.followup.send(
            embed=standings_embed(rows, page_url=page_url), view=StandingsView(rows, page_url)
        )
    except SheetError as exc:
        await sheet_failure(interaction, exc)


@client.tree.command(name="player", description="Look up a player in the current standings")
@app_commands.describe(name="Player name from the Lowlands League")
async def player(interaction: discord.Interaction, name: str) -> None:
    await interaction.response.defer()
    try:
        row = await asyncio.to_thread(client.sheet.player, name)
        if not row:
            await interaction.followup.send("No unique player match was found.", ephemeral=True)
            return
        row = await asyncio.to_thread(enrich_profile, row)
        await interaction.followup.send(embed=player_embed(row))
    except SheetError as exc:
        await sheet_failure(interaction, exc)


@client.tree.command(name="week", description="Show the challenges for a league week")
@app_commands.describe(number="Week number from 1 to 10")
async def week(interaction: discord.Interaction, number: app_commands.Range[int, 1, 10]) -> None:
    await interaction.response.defer()
    try:
        rows = await asyncio.to_thread(client.sheet.week, number)
        if not rows:
            await interaction.followup.send(f"No challenges are available for Week {number}.", ephemeral=True)
            return
        page_url = await asyncio.to_thread(client.sheet.tab_url, f"Week {number}")
        await interaction.followup.send(embed=week_embed(number, rows, page_url))
    except SheetError as exc:
        await sheet_failure(interaction, exc)


@client.tree.command(name="commands", description="Show all Lowlands League bot commands")
async def command_list(interaction: discord.Interaction) -> None:
    admin = is_admin(interaction.user)
    await interaction.response.send_message(
        embed=commands_embed(allow_admin=admin),
        view=CommandsView(allow_admin=admin),
        ephemeral=True,
    )


@client.tree.command(name="stats", description="Show a detailed Lowlands League player card")
@app_commands.describe(name="Player name from the Lowlands League")
async def stats(interaction: discord.Interaction, name: str) -> None:
    await interaction.response.defer()
    try:
        row = await asyncio.to_thread(client.sheet.player_stats, name)
        if not row:
            await interaction.followup.send("No unique player match was found.", ephemeral=True)
            return
        row = await asyncio.to_thread(enrich_profile, row)
        await interaction.followup.send(embed=stats_embed(row))
    except SheetError as exc:
        await sheet_failure(interaction, exc)


@client.tree.command(name="compare", description="Compare two Lowlands League players")
@app_commands.describe(player_one="First player", player_two="Second player")
async def compare(interaction: discord.Interaction, player_one: str, player_two: str) -> None:
    await interaction.response.defer()
    try:
        left, right = await asyncio.gather(
            asyncio.to_thread(client.sheet.player_stats, player_one),
            asyncio.to_thread(client.sheet.player_stats, player_two),
        )
        if not left or not right:
            await interaction.followup.send(
                "One or both player names were not a unique match.", ephemeral=True
            )
            return
        left, right = await asyncio.gather(
            asyncio.to_thread(enrich_profile, left),
            asyncio.to_thread(enrich_profile, right),
        )
        page_url = await asyncio.to_thread(client.sheet.tab_url, "Player Stats")
        await interaction.followup.send(embed=compare_embed(left, right, page_url))
    except SheetError as exc:
        await sheet_failure(interaction, exc)


@client.tree.command(name="cutoff", description="Show the current playoff qualification line")
async def cutoff(interaction: discord.Interaction) -> None:
    await interaction.response.defer()
    try:
        rows, page_url = await asyncio.gather(
            asyncio.to_thread(client.sheet.standings),
            asyncio.to_thread(client.sheet.tab_url, "Standings"),
        )
        await interaction.followup.send(embed=cutoff_embed(rows, page_url))
    except SheetError as exc:
        await sheet_failure(interaction, exc)


@client.tree.command(name="mode", description="Show a mode-specific leaderboard")
@app_commands.describe(mode="Scoring mode")
@app_commands.choices(
    mode=[
        app_commands.Choice(name="Moving", value="moving"),
        app_commands.Choice(name="No Move", value="nm"),
        app_commands.Choice(name="NMPZ", value="nmpz"),
    ]
)
async def mode(interaction: discord.Interaction, mode: app_commands.Choice[str]) -> None:
    await interaction.response.defer()
    try:
        rows, page_url = await asyncio.gather(
            asyncio.to_thread(client.sheet.mode_leaderboard, mode.value),
            asyncio.to_thread(client.sheet.tab_url, "Player Stats"),
        )
        await interaction.followup.send(embed=mode_embed(mode.value, rows, page_url))
    except SheetError as exc:
        await sheet_failure(interaction, exc)


@client.tree.command(name="form", description="Show the strongest recent Lowlands League form")
async def form(interaction: discord.Interaction) -> None:
    await interaction.response.defer()
    try:
        rows, page_url = await asyncio.gather(
            asyncio.to_thread(client.sheet.all_player_stats),
            asyncio.to_thread(client.sheet.tab_url, "Player Stats"),
        )
        await interaction.followup.send(embed=form_embed(rows, page_url))
    except SheetError as exc:
        await sheet_failure(interaction, exc)


@client.tree.command(name="country", description="Show a country-specific Lowlands leaderboard")
@app_commands.describe(country="Benelux country")
@app_commands.choices(
    country=[
        app_commands.Choice(name="Netherlands", value="nl"),
        app_commands.Choice(name="Belgium", value="be"),
        app_commands.Choice(name="Luxembourg", value="lu"),
    ]
)
async def country(interaction: discord.Interaction, country: app_commands.Choice[str]) -> None:
    await interaction.response.defer()
    try:
        rows, page_url = await asyncio.gather(
            asyncio.to_thread(client.sheet.standings),
            asyncio.to_thread(client.sheet.tab_url, "Standings"),
        )
        await interaction.followup.send(embed=country_embed(country.value, rows, page_url))
    except SheetError as exc:
        await sheet_failure(interaction, exc)


@client.tree.command(name="randommatch", description="Generate a random Lowlands League matchup")
async def randommatch(interaction: discord.Interaction) -> None:
    await interaction.response.defer()
    try:
        rows, page_url = await asyncio.gather(
            asyncio.to_thread(client.sheet.all_player_stats),
            asyncio.to_thread(client.sheet.tab_url, "Player Stats"),
        )
        active = [row for row in rows if str(row.get("status") or "").casefold() != "disqualified"]
        if len(active) < 2:
            await interaction.followup.send("Not enough active players are available.", ephemeral=True)
            return
        left, right = secrets.SystemRandom().sample(active, 2)
        await interaction.followup.send(embed=random_match_embed(left, right, page_url))
    except SheetError as exc:
        await sheet_failure(interaction, exc)


@client.tree.command(name="linkplayer", description="Link your Discord account to a Lowlands player")
@app_commands.describe(name="Your player name in the league sheet")
async def linkplayer(interaction: discord.Interaction, name: str) -> None:
    if interaction.guild is None:
        return
    await interaction.response.defer(ephemeral=True)
    try:
        row = await asyncio.to_thread(client.sheet.player_stats, name)
        if not row:
            await interaction.followup.send("No unique player match was found.", ephemeral=True)
            return
        await save_player_link(interaction.guild, interaction.user.id, str(row["player"]))
        await interaction.followup.send(f"Your Discord account is now linked to **{row['player']}**.", ephemeral=True)
    except (SheetError, discord.HTTPException, RuntimeError) as exc:
        await sheet_failure(interaction, exc)


@client.tree.command(name="whoami", description="Show your personal Lowlands League dashboard")
async def whoami(interaction: discord.Interaction) -> None:
    if interaction.guild is None:
        return
    await interaction.response.defer(ephemeral=True)
    try:
        row = await resolved_member_player(interaction.guild, interaction.user)
        if not row:
            await interaction.followup.send("I could not match you yet. Use `/linkplayer` once.", ephemeral=True)
            return
        row = await asyncio.to_thread(enrich_profile, row)
        await interaction.followup.send(embed=stats_embed(row), ephemeral=True)
    except SheetError as exc:
        await sheet_failure(interaction, exc)


async def send_overview(interaction: discord.Interaction, kind: str) -> None:
    await interaction.response.defer()
    try:
        stats_rows, standings_rows, insights, page_url = await asyncio.gather(
            asyncio.to_thread(client.sheet.all_player_stats),
            asyncio.to_thread(client.sheet.standings),
            asyncio.to_thread(client.sheet.season_insights),
            asyncio.to_thread(client.sheet.tab_url, "Player Stats"),
        )
        builders = {
            "movers": lambda: movers_embed(stats_rows, page_url),
            "battle": lambda: battle_embed(standings_rows, page_url),
            "nations": lambda: nations_embed(standings_rows, page_url),
            "recap": lambda: recap_embed(stats_rows, page_url),
            "achievements": lambda: achievements_embed(stats_rows, standings_rows, insights, page_url),
            "milestones": lambda: milestones_embed(stats_rows, page_url),
        }
        await interaction.followup.send(embed=builders[kind]())
    except SheetError as exc:
        await sheet_failure(interaction, exc)


@client.tree.command(name="movers", description="Show the biggest week-on-week rises and falls")
async def movers(interaction: discord.Interaction) -> None:
    await send_overview(interaction, "movers")


@client.tree.command(name="battle", description="Show the closest battle around the playoff cutoff")
async def battle(interaction: discord.Interaction) -> None:
    await send_overview(interaction, "battle")


@client.tree.command(name="nations", description="Compare Netherlands, Belgium and Luxembourg")
async def nations(interaction: discord.Interaction) -> None:
    await send_overview(interaction, "nations")


@client.tree.command(name="recap", description="Generate the latest Lowlands League weekly recap")
async def recap(interaction: discord.Interaction) -> None:
    await send_overview(interaction, "recap")


@client.tree.command(name="achievements", description="Show current season achievement cards")
async def achievements(interaction: discord.Interaction) -> None:
    await send_overview(interaction, "achievements")


@client.tree.command(name="milestones", description="Show current league records and milestones")
async def milestones(interaction: discord.Interaction) -> None:
    await send_overview(interaction, "milestones")


@client.tree.command(name="predict", description="Predict a playoff matchup from current league form")
@app_commands.describe(player_one="First player", player_two="Second player")
async def predict(interaction: discord.Interaction, player_one: str, player_two: str) -> None:
    await interaction.response.defer()
    try:
        left, right = await asyncio.gather(
            asyncio.to_thread(client.sheet.player_stats, player_one),
            asyncio.to_thread(client.sheet.player_stats, player_two),
        )
        if not left or not right:
            await interaction.followup.send("One or both player names were not a unique match.", ephemeral=True)
            return
        page_url = await asyncio.to_thread(client.sheet.tab_url, "Player Stats")
        await interaction.followup.send(embed=prediction_embed(left, right, page_url))
    except SheetError as exc:
        await sheet_failure(interaction, exc)


@client.tree.command(name="mymatch", description="Open your active tournament match")
async def mymatch(interaction: discord.Interaction) -> None:
    await interaction.response.defer(ephemeral=True)
    try:
        match = await asyncio.to_thread(client.tournament.match_for_user, interaction.user.id, interaction.user.name, getattr(interaction.user, "display_name", ""))
        if not match:
            await interaction.followup.send(NO_MATCH, ephemeral=True)
            return
        if not any(client.links):
            client.use_links((await asyncio.to_thread(client.tournament.bracket)).get("config") or {})
        message = await interaction.followup.send(ephemeral=True, wait=True, **match_card(match))
        client.remember_card(interaction.user.id, match, message)
    except TournamentError as exc:
        await tournament_failure(interaction, exc)


@client.tree.command(name="register", description="Register for the GeoNederland Tournament")
@app_commands.describe(player="Your tournament display name", geoguessr_profile="GeoGuessr profile URL or user ID", country="Two-letter country code, e.g. NL (allowed countries depend on the tournament)")
async def register(interaction: discord.Interaction, player: str, geoguessr_profile: str, country: str) -> None:
    await interaction.response.defer(ephemeral=True)
    try:
        result = await asyncio.to_thread(
            client.tournament.post, "register", player=player, geoguessr_profile=geoguessr_profile, country=country,
            discord_user_id=str(interaction.user.id), discord_name=interaction.user.name,
            discord_display_name=getattr(interaction.user, "display_name", ""),
        )
        client.update_role_soon(interaction.user.id, result)
        sent = await send_registration_dm(interaction.user, result)
        embed = tournament_registration_embed(result, "register")
        embed.add_field(
            name="Confirmation",
            value="Also sent to your DMs." if sent else "Could not DM you. Allow DMs from server members to get one.",
            inline=False,
        )
        await interaction.followup.send(embed=embed, ephemeral=True)
    except TournamentError as exc:
        await tournament_failure(interaction, exc)


@client.tree.command(name="checkin", description="Confirm that you are present for the GeoNederland Tournament")
async def checkin(interaction: discord.Interaction) -> None:
    await interaction.response.defer(ephemeral=True)
    try:
        result = await asyncio.to_thread(
            client.tournament.post, "checkin", discord_user_id=str(interaction.user.id),
            discord_name=interaction.user.name, discord_display_name=getattr(interaction.user, "display_name", ""),
        )
        await interaction.followup.send(embed=tournament_registration_embed(result, "checkin"), ephemeral=True)
    except TournamentError as exc:
        await tournament_failure(interaction, exc)


@client.tree.command(name="unregister", description="Withdraw your GeoNederland Tournament registration")
async def unregister(interaction: discord.Interaction) -> None:
    await interaction.response.defer(ephemeral=True)
    try:
        result = await asyncio.to_thread(
            client.tournament.post, "unregister", discord_user_id=str(interaction.user.id),
            discord_name=interaction.user.name, discord_display_name=getattr(interaction.user, "display_name", ""),
        )
        client.update_role_soon(interaction.user.id, result)
        await interaction.followup.send(embed=tournament_registration_embed(result, "unregister"), ephemeral=True)
    except TournamentError as exc:
        await tournament_failure(interaction, exc)


@client.tree.command(name="bracket", description="Show the current tournament bracket")
async def bracket(interaction: discord.Interaction) -> None:
    await interaction.response.defer()
    try:
        payload = await asyncio.to_thread(client.tournament.bracket)
        if is_hidden(payload.get("config")):
            await hidden_reply(interaction, embed=tournament_bracket_embed(payload))
            return
        await interaction.followup.send(embed=tournament_bracket_embed(payload))
    except TournamentError as exc:
        await tournament_failure(interaction, exc)


async def hidden_reply(interaction: discord.Interaction, **content: object) -> None:
    """Hidden tournament: everyone sees a neutral answer; an admin also gets the real one, privately."""
    await interaction.followup.send(NOT_PUBLIC)
    if is_admin(interaction.user):
        await interaction.followup.send(content=HIDDEN_PREFIX.strip(), ephemeral=True, allowed_mentions=discord.AllowedMentions.none(), **content)


@client.tree.command(name="results", description="Completed matches of the active tournament")
async def results(interaction: discord.Interaction) -> None:
    await interaction.response.defer()
    try:
        payload = await asyncio.to_thread(client.tournament.bracket)
        name = str((payload.get("config") or {}).get("Tournament Name") or "")
        if is_hidden(payload.get("config")):
            await hidden_reply(interaction, embed=discord.Embed(description=results_text(payload.get("matches") or [], name)))
            return
        await interaction.followup.send(results_text(payload.get("matches") or [], name), allowed_mentions=discord.AllowedMentions.none())
    except TournamentError as exc:
        await tournament_failure(interaction, exc)


@client.tree.command(name="uitslagen", description="Uitslagen van het actieve toernooi")
async def uitslagen(interaction: discord.Interaction) -> None:
    await results.callback(interaction)


# Words for the announcement setting: "on" = everything, "results" = only results and now on stream, "off" = nothing.
ANNOUNCEMENT_WORDS = {
    "true": "all", "on": "all", "aan": "all", "all": "all", "alles": "all",
    "results": "results", "result": "results", "uitslagen": "results",
    "false": "off", "off": "off", "uit": "off",
}


def set_announcement_mode(config: AdminConfig, choice: str) -> None:
    config.tournament_announcements = choice != "off"
    if choice != "off":
        config.tournament_announcement_mode = choice


def announcement_mode_text(config: AdminConfig) -> str:
    if not config.tournament_announcements:
        return "Tournament announcements are now off."
    if config.tournament_announcement_mode == "results":
        return "Tournament announcements are now on for results and now on stream only (no starting soon or schedule updates)."
    return "Tournament announcements are now on (all messages)."


@client.tree.command(name="tournamentannouncements", description="Choose which automatic tournament announcements the bot posts")
@app_commands.default_permissions(administrator=True)
@app_commands.describe(mode="All messages, only results (and now on stream), or off")
@app_commands.choices(
    mode=[
        app_commands.Choice(name="All", value="all"),
        app_commands.Choice(name="Results only", value="results"),
        app_commands.Choice(name="Off", value="off"),
    ]
)
async def tournamentannouncements(interaction: discord.Interaction, mode: app_commands.Choice[str]) -> None:
    if not is_admin(interaction.user) or interaction.guild is None:
        return
    await interaction.response.defer(ephemeral=True)
    config = await read_admin_config(interaction.guild)
    set_announcement_mode(config, mode.value)
    await write_admin_config(interaction.guild, config)
    await interaction.followup.send(announcement_mode_text(config), ephemeral=True)


@client.tree.command(name="rules", description="Open the current tournament regulations")
async def rules(interaction: discord.Interaction) -> None:
    await interaction.response.defer(ephemeral=True)
    try:
        payload = await asyncio.to_thread(client.tournament.bracket)
        await interaction.followup.send(embed=tournament_rules_embed(payload), ephemeral=True)
    except TournamentError as exc:
        await tournament_failure(interaction, exc)


@client.tree.command(name="releasematch", description="Allow a highlighted tournament match to start")
@app_commands.default_permissions(administrator=True)
@app_commands.describe(match_id="Match ID from the tournament bracket")
async def releasematch(interaction: discord.Interaction, match_id: str) -> None:
    if not is_admin(interaction.user):
        return
    await interaction.response.defer(ephemeral=True)
    try:
        match = await asyncio.to_thread(
            client.tournament.post,
            "release",
            match_id=match_id,
            actor=str(interaction.user.id),
        )
        await interaction.followup.send(embed=tournament_match_embed(match), ephemeral=True)
    except TournamentError as exc:
        await tournament_failure(interaction, exc)


@client.tree.command(name="highlightmatch", description="Mark or unmark a featured tournament match")
@app_commands.default_permissions(administrator=True)
@app_commands.describe(match_id="Match ID from the tournament bracket", highlighted="Whether this is a broadcast match")
async def highlightmatch(interaction: discord.Interaction, match_id: str, highlighted: bool) -> None:
    if not is_admin(interaction.user):
        return
    await interaction.response.defer(ephemeral=True)
    try:
        match = await asyncio.to_thread(
            client.tournament.post,
            "highlight",
            match_id=match_id,
            actor=str(interaction.user.id),
            highlighted=highlighted,
        )
        await interaction.followup.send(embed=tournament_match_embed(match), ephemeral=True)
    except TournamentError as exc:
        await tournament_failure(interaction, exc)


@client.tree.command(name="resolvematch", description="Confirm a tournament match result and advance its winner")
@app_commands.default_permissions(administrator=True)
@app_commands.describe(match_id="Match ID", winner="Exact player name", score="Final series score, for example 2-1")
async def resolvematch(interaction: discord.Interaction, match_id: str, winner: str, score: str) -> None:
    if not is_admin(interaction.user):
        return
    await interaction.response.defer(ephemeral=True)
    try:
        match = await asyncio.to_thread(
            client.tournament.post,
            "resolve",
            match_id=match_id,
            actor=str(interaction.user.id),
            winner=winner,
            score=score,
        )
        await interaction.followup.send(embed=tournament_match_embed(match), ephemeral=True)
    except TournamentError as exc:
        await tournament_failure(interaction, exc)


# Nederlandse slash-commandaliassen. De Engelse varianten blijven beschikbaar
# voor internationale deelnemers en bestaande documentatie.
@client.tree.command(name="inschrijven", description="Schrijf je in voor het GeoNederland-toernooi")
@app_commands.describe(speler="Je spelersnaam", geoguessr_profiel="GeoGuessr-profiel-URL of gebruikers-ID", land="Landcode van twee letters, bijv. NL (welke landen mogen, hangt af van het toernooi)")
async def inschrijven(interaction: discord.Interaction, speler: str, geoguessr_profiel: str, land: str) -> None:
    await register.callback(interaction, speler, geoguessr_profiel, land)


@client.tree.command(name="inchecken", description="Bevestig dat je aanwezig bent voor het toernooi")
async def inchecken(interaction: discord.Interaction) -> None:
    await checkin.callback(interaction)


@client.tree.command(name="uitschrijven", description="Trek je inschrijving voor het toernooi in")
async def uitschrijven(interaction: discord.Interaction) -> None:
    await unregister.callback(interaction)


@client.tree.command(name="mijnwedstrijd", description="Open je actieve toernooiwedstrijd")
async def mijnwedstrijd(interaction: discord.Interaction) -> None:
    await mymatch.callback(interaction)


@client.tree.command(name="schema", description="Toon het actuele toernooischema")
async def schema(interaction: discord.Interaction) -> None:
    await bracket.callback(interaction)


@client.tree.command(name="reglement", description="Open het actuele toernooireglement")
async def reglement(interaction: discord.Interaction) -> None:
    await rules.callback(interaction)


@client.tree.command(name="wedstrijdvrijgeven", description="Geef een uitgelichte wedstrijd vrij om te starten")
@app_commands.default_permissions(administrator=True)
@app_commands.describe(wedstrijd_id="Wedstrijd-ID uit het toernooischema")
async def wedstrijdvrijgeven(interaction: discord.Interaction, wedstrijd_id: str) -> None:
    await releasematch.callback(interaction, wedstrijd_id)


@client.tree.command(name="wedstrijduitlichten", description="Markeer een wedstrijd als uitgelichte uitzending")
@app_commands.default_permissions(administrator=True)
@app_commands.describe(wedstrijd_id="Wedstrijd-ID", uitgelicht="Wel of niet uitlichten")
async def wedstrijduitlichten(interaction: discord.Interaction, wedstrijd_id: str, uitgelicht: bool) -> None:
    await highlightmatch.callback(interaction, wedstrijd_id, uitgelicht)


@client.tree.command(name="uitslagbevestigen", description="Bevestig de uitslag en plaats de winnaar door")
@app_commands.default_permissions(administrator=True)
@app_commands.describe(wedstrijd_id="Wedstrijd-ID", winnaar="Exacte spelersnaam", score="Eindstand, bijvoorbeeld 2-1")
async def uitslagbevestigen(interaction: discord.Interaction, wedstrijd_id: str, winnaar: str, score: str) -> None:
    await resolvematch.callback(interaction, wedstrijd_id, winnaar, score)


async def admin_failure(interaction: discord.Interaction, error: Exception) -> None:
    logging.exception("Admin configuration command failed", exc_info=error)
    message = f"Admin configuration failed: {error}"
    if interaction.response.is_done():
        await interaction.followup.send(message, ephemeral=True)
    else:
        await interaction.response.send_message(message, ephemeral=True)


@client.tree.command(name="adminconfig", description="Show the central reminder configuration")
@app_commands.default_permissions(administrator=True)
async def adminconfig(interaction: discord.Interaction) -> None:
    if interaction.guild is None or not is_admin(interaction.user):
        return
    config = await read_admin_config(interaction.guild)
    await interaction.response.send_message(embed=admin_config_embed(config), ephemeral=True)


@client.tree.command(name="setannouncement", description="Set the channel used for league announcements")
@app_commands.default_permissions(administrator=True)
@app_commands.describe(channel="Announcement channel for all automatic reminders")
async def setannouncement(interaction: discord.Interaction, channel: discord.TextChannel) -> None:
    if interaction.guild is None or not is_admin(interaction.user):
        return
    try:
        config = await read_admin_config(interaction.guild)
        config.announcement_channel_id = str(channel.id)
        await write_admin_config(interaction.guild, config)
        await interaction.response.send_message(f"Announcement channel set to {channel.mention}.", ephemeral=True)
    except (discord.Forbidden, discord.HTTPException, RuntimeError) as exc:
        await admin_failure(interaction, exc)


@client.tree.command(name="setupreminders", description="Configure the reminder channel and role together")
@app_commands.default_permissions(administrator=True)
@app_commands.describe(channel="Announcement channel", role="Role mentioned by Friday reminders")
async def setupreminders(interaction: discord.Interaction, channel: discord.TextChannel, role: discord.Role) -> None:
    if interaction.guild is None or not is_admin(interaction.user):
        return
    try:
        config = await read_admin_config(interaction.guild)
        config.announcement_channel_id = str(channel.id)
        config.reminder_role_id = str(role.id)
        await write_admin_config(interaction.guild, config)
        await interaction.response.send_message(
            f"Central reminder configuration saved: {channel.mention} · {role.mention}.",
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )
    except (discord.Forbidden, discord.HTTPException, RuntimeError) as exc:
        await admin_failure(interaction, exc)


@client.tree.command(name="setreminderrole", description="Set the role mentioned by Friday reminders")
@app_commands.default_permissions(administrator=True)
@app_commands.describe(role="Role to mention in the Friday reminder")
async def setreminderrole(interaction: discord.Interaction, role: discord.Role) -> None:
    if interaction.guild is None or not is_admin(interaction.user):
        return
    try:
        config = await read_admin_config(interaction.guild)
        config.reminder_role_id = str(role.id)
        await write_admin_config(interaction.guild, config)
        await interaction.response.send_message(f"Friday reminder role set to {role.mention}.", ephemeral=True)
    except (discord.Forbidden, discord.HTTPException, RuntimeError) as exc:
        await admin_failure(interaction, exc)


@client.tree.command(name="reminders", description="Enable or disable automatic league reminders")
@app_commands.default_permissions(administrator=True)
@app_commands.describe(enabled="Whether automatic reminders may be sent")
async def reminders_toggle(interaction: discord.Interaction, enabled: bool) -> None:
    if interaction.guild is None or not is_admin(interaction.user):
        return
    try:
        config = await read_admin_config(interaction.guild)
        config.reminders_enabled = enabled
        await write_admin_config(interaction.guild, config)
        await interaction.response.send_message(
            f"Automatic reminders are now **{'enabled' if enabled else 'disabled'}**.", ephemeral=True
        )
    except (discord.Forbidden, discord.HTTPException, RuntimeError) as exc:
        await admin_failure(interaction, exc)


@client.tree.command(name="testreminder", description="Send a mention-free test to the announcement channel")
@app_commands.default_permissions(administrator=True)
async def testreminder(interaction: discord.Interaction) -> None:
    if interaction.guild is None or not is_admin(interaction.user):
        return
    await interaction.response.defer(ephemeral=True)
    try:
        config = await read_admin_config(interaction.guild)
        channel = await send_test_reminder(interaction.guild, config)
        await interaction.followup.send(f"Mention-free test sent to {channel.mention}.", ephemeral=True)
    except (discord.Forbidden, discord.HTTPException, ValueError) as exc:
        await admin_failure(interaction, exc)


async def health(_: web.Request) -> web.Response:
    latency = client.latency * 1000
    return web.json_response(
        {"ok": client.is_ready(), "latency_ms": round(latency) if math.isfinite(latency) else None}
    )


async def run() -> None:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(message)s")
    app = web.Application()
    app.router.add_get("/health", health)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", int(os.environ.get("PORT", "8080"))).start()
    try:
        await client.start(required_env("DISCORD_BOT_TOKEN"))
    finally:
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(run())
