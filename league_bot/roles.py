"""A Discord role per tournament: created by the bot, named after the tournament, kept on every registered player.

The role ID lives in the "Discord Role ID" column of the Tournaments tab. Register/unregister (Discord or website)
give or take the role at once; a sync every few minutes catches everything else and fills in existing players.
Hidden practice tournaments get no role.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any

import discord

# Statuses in the Tournament Players tab that keep the role.
PLAYING = {"Registered", "Checked In"}
SYNC_SECONDS = 5 * 60

_lock = asyncio.Lock()


@dataclass
class RoleSyncResult:
    tournament: str = ""
    role: discord.Role | None = None
    created: bool = False
    have: int = 0
    added: int = 0
    removed: int = 0
    not_in_server: int = 0
    skipped: str = ""
    errors: list[str] = field(default_factory=list)

    def text(self) -> str:
        if self.skipped:
            return self.skipped
        lines = [f"**{self.tournament}** · role {self.role.mention if self.role else '—'}"]
        if self.created:
            lines.append("Role created.")
        lines.append(f"{self.have} registered player(s) have the role · given to {self.added}, taken from {self.removed} just now.")
        if self.not_in_server:
            lines.append(f"{self.not_in_server} registered player(s) are not in the server.")
        lines += [f"⚠️ {error}" for error in self.errors[:5]]
        return "\n".join(lines)


def _wants_role(status: Any) -> bool:
    return str(status or "") in PLAYING


async def _ensure_role(guild: discord.Guild, api: Any, data: dict[str, Any], result: RoleSyncResult) -> discord.Role | None:
    role_id = str(data.get("discord_role_id") or "")
    role = guild.get_role(int(role_id)) if role_id.isdigit() else None
    if role is not None:
        return role
    name = (str(data.get("name") or "").strip() or "Tournament")[:100]
    role = await guild.create_role(name=name, mentionable=True, reason="Tournament role for registered players")
    await asyncio.to_thread(api.post, "set_role", discord_role_id=str(role.id), tournament_id=str(data.get("tournament_id") or ""))
    result.created = True
    return role


async def sync_tournament_roles(guild: discord.Guild | None, api: Any) -> RoleSyncResult:
    """Make the role match the Tournament Players tab for the active tournament."""
    result = RoleSyncResult()
    if guild is None or not getattr(api, "configured", False):
        result.skipped = "No server or tournament API configured."
        return result
    async with _lock:
        data = await asyncio.to_thread(api.post, "role_sync")
        result.tournament = str(data.get("name") or "")
        if data.get("hidden"):
            result.skipped = f"**{result.tournament}** is a Hidden practice run: no role."
            return result
        role = result.role = await _ensure_role(guild, api, data, result)
        if role is None:
            return result
        for player in data.get("players") or []:
            user_id = str(player.get("discord_user_id") or "")
            member = guild.get_member(int(user_id)) if user_id.isdigit() else None
            if member is None:
                result.not_in_server += _wants_role(player.get("status"))
                continue
            try:
                if _wants_role(player.get("status")) and role not in member.roles:
                    await member.add_roles(role, reason="Registered for the tournament")
                    result.added += 1
                elif not _wants_role(player.get("status")) and role in member.roles:
                    await member.remove_roles(role, reason="No longer registered for the tournament")
                    result.removed += 1
            except discord.HTTPException as exc:
                result.errors.append(f"{member.display_name}: {exc.text or exc}")
            if role in member.roles:
                result.have += 1
    return result


async def apply_registration_role(guild: discord.Guild | None, api: Any, user_id: int, registration: dict[str, Any]) -> None:
    """Right after a register/check-in/unregister: give or take the role for this one player."""
    if guild is None:
        return
    role_id = str(registration.get("discord_role_id") or "")
    role = guild.get_role(int(role_id)) if role_id.isdigit() else None
    if role is None:
        # No role yet (first registration of this tournament): the sync creates it and covers this player too.
        try:
            await sync_tournament_roles(guild, api)
        except Exception:
            logging.exception("Tournament role sync failed")
        return
    member = guild.get_member(user_id)
    if member is None:
        return
    try:
        if _wants_role(registration.get("status")) and role not in member.roles:
            await member.add_roles(role, reason="Registered for the tournament")
        elif not _wants_role(registration.get("status")) and role in member.roles:
            await member.remove_roles(role, reason="Withdrew from the tournament")
    except discord.HTTPException:
        logging.exception("Could not update the tournament role")
