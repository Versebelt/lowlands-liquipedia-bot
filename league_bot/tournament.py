"""Tournament bridge between Discord and the Admin spreadsheet web app."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urlencode

import discord
import requests

from .match_help import CLOSED, both, next_step, on_stream, show_presets


class TournamentError(RuntimeError):
    """Raised when the tournament web app rejects or cannot serve a request."""


@dataclass
class TournamentApi:
    url: str = ""
    secret: str = ""
    timeout: int = 30

    @classmethod
    def from_env(cls) -> "TournamentApi":
        return cls(
            os.environ.get("TOURNAMENT_API_URL", "").strip(),
            os.environ.get("TOURNAMENT_API_SECRET", "").strip(),
        )

    @property
    def configured(self) -> bool:
        return bool(self.url and self.secret)

    def _require_config(self) -> None:
        if not self.configured:
            raise TournamentError(
                "Tournament control is not configured yet. Set TOURNAMENT_API_URL and "
                "TOURNAMENT_API_SECRET on Render."
            )

    @staticmethod
    def _request_failed(exc: Exception) -> TournamentError:
        # requests puts the full URL, including the secret query parameter, in
        # its messages. Report only the error type and HTTP status.
        response = getattr(exc, "response", None)
        status = f" HTTP {response.status_code}" if response is not None else ""
        return TournamentError(f"Tournament API request failed ({type(exc).__name__}{status}).")

    def _payload(self, response: requests.Response) -> dict[str, Any]:
        try:
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError) as exc:
            raise self._request_failed(exc) from None
        if not payload.get("ok"):
            error = str(payload.get("error") or "Tournament API rejected the request.")
            raise TournamentError(error.replace(self.secret, "***") if self.secret else error)
        return payload

    def get(self, action: str, **parameters: object) -> dict[str, Any]:
        self._require_config()
        query = urlencode({"secret": self.secret, "action": action, **parameters})
        try:
            response = requests.get(f"{self.url}?{query}", timeout=self.timeout)
        except requests.RequestException as exc:
            raise self._request_failed(exc) from None
        return self._payload(response)

    def post(self, action: str, **parameters: object) -> dict[str, Any]:
        self._require_config()
        body = {"secret": self.secret, "action": action, **parameters}
        try:
            response = requests.post(self.url, json=body, timeout=self.timeout)
        except requests.RequestException as exc:
            raise self._request_failed(exc) from None
        return self._payload(response).get("data", {})

    def match_for_user(
        self, discord_user_id: int, discord_name: str = "", discord_display_name: str = ""
    ) -> dict[str, Any] | None:
        return self.get(
            "match",
            discord_user_id=str(discord_user_id),
            discord_name=discord_name,
            discord_display_name=discord_display_name,
        ).get("match")

    def bracket(self) -> dict[str, Any]:
        return self.get("bracket")


def tournament_match_embed(
    match: dict[str, Any], bracket_url: str = "", rules_url: str = "", *, private: bool = True
) -> discord.Embed:
    """Build a match card; pass private=False for messages visible to the whole channel."""
    highlighted = bool(match.get("highlighted"))
    player_one = str(match.get("player1") or "TBD")
    player_two = str(match.get("player2") or "TBD")
    title = f"{match.get('round', 'Match')} · {match.get('match_id', '')}"
    description = (
        f"## {player_one}  **vs**  {player_two}\n"
        f"Best of {match.get('best_of', 3)}"
    )
    embed = discord.Embed(
        title=title,
        description=description,
        color=0xF47806 if highlighted else 0x01397A,
        url=bracket_url or None,
    )
    embed.add_field(name="👉 Nu doen · Next step", value=next_step(match), inline=False)
    ready_one = "Ready" if match.get("player1_ready") else "Not ready"
    ready_two = "Ready" if match.get("player2_ready") else "Not ready"
    embed.add_field(name="Players", value=f"{match.get('player1')}: **{ready_one}**\n{match.get('player2')}: **{ready_two}**", inline=True)
    embed.add_field(name="Series", value=str(match.get("series_score") or "0-0"), inline=True)
    embed.add_field(name="Status", value=str(match.get("status") or "Unknown"), inline=False)
    closed = str(match.get("status")) in CLOSED
    if not closed and not on_stream(match):
        if show_presets(match) and any(match.get("presets") or []):
            embed.add_field(
                name="Presets",
                value=both(
                    "De presets zetten alles goed: map, tijd, HP en rondes. Je hoeft zelf niets in te stellen."
                    + ("" if private else " Je vindt ze in `/mymatch`."),
                    "The presets set everything: map, time, HP and rounds. No need to change any settings.",
                ),
                inline=False,
            )
        embed.add_field(
            name="Uitslag",
            value=both(
                "Na elke game: GeoGuessr → **My Activities** → open het duel → kopieer de link → **Uitslag insturen**. "
                "De stand wordt automatisch verwerkt. Voorbeeld: `geoguessr.com/duels/.../summary`",
                "After every game: GeoGuessr → My Activities → open the duel → copy the link → Uitslag insturen. "
                "The score updates automatically.",
            ),
            inline=False,
        )
    if match.get("party_url"):
        party = (
            f"[Open GeoGuessr party]({match['party_url']})"
            if private
            else "De partylink staat klaar. Open hem privé met `/mymatch`."
        )
        embed.add_field(name="Party", value=party, inline=False)
    if match.get("stream_url"):
        embed.add_field(name="Broadcast", value=f"[Watch the stream]({match['stream_url']})", inline=False)
    if rules_url:
        embed.add_field(name="Reglement", value=f"[Lees het volledige toernooireglement]({rules_url})", inline=False)
    embed.set_footer(text="Je krijgt een DM als er iets verandert · You get a DM when something changes" if private else "The Google Sheet bracket is the official tournament record.")
    return embed


def tournament_bracket_embed(payload: dict[str, Any]) -> discord.Embed:
    config = payload.get("config") or {}
    matches = sorted(payload.get("matches") or [], key=lambda item: int(item.get("order") or 0))
    title = str(config.get("Tournament Name") or "GeoNederland Tournament")
    bracket_url = str(config.get("Public Bracket URL") or "")
    rules_url = str(config.get("Rules URL") or "")
    embed = discord.Embed(title=title, color=0x01397A, url=bracket_url or None)
    if rules_url:
        embed.description = f"[Lees het volledige toernooireglement]({rules_url})"
    checkin_opens = _discord_timestamp(config.get("Check-in Opens At"))
    checkin_closes = _discord_timestamp(
        config.get("Check-in Closes At") or (config.get("Start At") if checkin_opens else None)
    )
    if checkin_opens or checkin_closes:
        window = " tot ".join(value for value in (checkin_opens, checkin_closes) if value)
        embed.add_field(name="Check-in", value=window, inline=False)
    # Walkovers only fill the message; keep them when there is nothing else to show.
    matches = [m for m in matches if "BYE" not in (m.get("player1"), m.get("player2"))] or matches
    current_round = None
    lines: list[str] = []
    fields: list[tuple[str, str]] = []
    for match in matches:
        round_name = str(match.get("round") or "Bracket")
        if current_round is not None and round_name != current_round:
            fields.append((current_round, "\n".join(lines) or "—"))
            lines = []
        current_round = round_name
        feature = " 📺" if match.get("highlighted") else ""
        score = f" · {match.get('series_score')}" if match.get("series_score") and match.get("series_score") != "0-0" else ""
        lines.append(
            f"`{match.get('match_id', '')}` **{match.get('player1', 'TBD')}** vs "
            f"**{match.get('player2', 'TBD')}**{score}{feature}\n"
            f"└ {match.get('status', 'Unknown')}"
        )
    if current_round is not None:
        fields.append((current_round, "\n".join(lines) or "—"))
    for name, value in fields:
        if len(embed) + len(name) > 4900 or len(embed.fields) >= 24:
            break
        embed.add_field(name=name, value=_fit(value), inline=False)
    embed.set_footer(text="📺 Highlighted match · Results update from the official Sheet")
    return embed


def _fit(value: str, limit: int = 850) -> str:
    """Whole matches (two lines each) up to the limit; Discord refuses a field above 1024 and an embed above 6000."""
    lines = value.split("\n")
    shown = lines
    while len("\n".join(shown)) > limit and len(shown) > 2:
        shown = shown[:-2]
    rest = (len(lines) - len(shown)) // 2
    return "\n".join(shown) + (f"\n… en nog {rest} · and {rest} more" if rest else "")


def _discord_timestamp(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return ""
    return f"<t:{int(parsed.timestamp())}:F>"


def tournament_rules_embed(payload: dict[str, Any]) -> discord.Embed:
    config = payload.get("config") or {}
    title = str(config.get("Tournament Name") or "GeoNederland Tournament")
    rules_url = str(config.get("Rules URL") or "").strip()
    if not rules_url:
        return discord.Embed(
            title=f"{title} · Reglement",
            description="Er is voor dit toernooi nog geen openbare reglementlink ingesteld.",
            color=0xF47806,
        )
    return discord.Embed(
        title=f"{title} · Reglement",
        description=f"[Open het volledige toernooireglement]({rules_url})",
        color=0x01397A,
        url=rules_url,
    )


def tournament_registration_dm_embed(player: dict[str, Any]) -> discord.Embed:
    """The confirmation a player keeps in their DMs after /register (the slash reply disappears)."""
    where = str(player.get("province") or player.get("country") or "—")
    embed = discord.Embed(
        title="You are registered!" if player.get("created") else "Your registration is updated",
        description=f"**{player.get('player', 'Unknown')}** · {where}\n\n"
        "Check-in happens in the GeoNederland Discord shortly before the start. Keep an eye on the announcements.",
        color=0xF47806,
    )
    embed.add_field(name="Status", value=str(player.get("status") or "Registered"), inline=True)
    embed.set_footer(text="Withdraw: reply !unregister here, or use the sign-up page on geonederland.gg")
    return embed


async def send_registration_dm(user: Any, player: dict[str, Any]) -> bool:
    """Best effort: False when the player has DMs from server members turned off."""
    try:
        await user.send(embed=tournament_registration_dm_embed(player))
        return True
    except (discord.Forbidden, discord.HTTPException):
        return False


def tournament_registration_embed(player: dict[str, Any], action: str) -> discord.Embed:
    messages = {
        "register": "Registration saved",
        "checkin": "Check-in confirmed",
        "unregister": "Registration withdrawn",
    }
    embed = discord.Embed(
        title=messages.get(action, "Tournament registration"),
        description=f"**{player.get('player', 'Unknown')}** · {player.get('country', '—')}",
        color=0x35C27C if player.get("checked_in") else (0xF47806 if action == "unregister" else 0x01397A),
    )
    embed.add_field(name="Status", value=str(player.get("status") or "Registered"), inline=True)
    embed.add_field(name="GeoGuessr ID", value=f"`{player.get('geoguessr_user_id', '')}`", inline=True)
    embed.set_footer(text="GeoNederland Tournament · The Admin Sheet is the official player list")
    return embed
