import unittest
from unittest.mock import AsyncMock, MagicMock

from league_bot import roles


class FakeRole:
    def __init__(self, role_id, name="Oliebollen Open"):
        self.id, self.name, self.mention = role_id, name, f"<@&{role_id}>"


class FakeMember:
    def __init__(self, user_id, role_list=()):
        self.id, self.display_name, self.roles = user_id, f"m{user_id}", list(role_list)
        self.add_roles = AsyncMock(side_effect=lambda role, reason=None: self.roles.append(role))
        self.remove_roles = AsyncMock(side_effect=lambda role, reason=None: self.roles.remove(role))


class FakeGuild:
    def __init__(self, members, role_list=()):
        self.members = {m.id: m for m in members}
        self.role_list = {r.id: r for r in role_list}
        self.create_role = AsyncMock(side_effect=self._create)

    async def _create(self, name, mentionable, reason):
        role = FakeRole(999, name)
        self.role_list[999] = role
        return role

    def get_role(self, role_id):
        return self.role_list.get(role_id)

    def get_member(self, user_id):
        return self.members.get(user_id)


def api_with(data):
    api = MagicMock(configured=True)
    calls = []

    def post(action, **params):
        calls.append((action, params))
        return data if action == "role_sync" else {}

    api.post.side_effect = post
    return api, calls


class RoleSyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_creates_role_once_and_matches_the_sheet(self):
        stays, leaves, newcomer = FakeMember(1), FakeMember(2), FakeMember(3)
        guild = FakeGuild([stays, leaves, newcomer])
        api, calls = api_with({"tournament_id": "oo", "name": "Oliebollen Open", "discord_role_id": "", "players": [
            {"discord_user_id": "1", "status": "Registered"}, {"discord_user_id": "2", "status": "Withdrawn"},
            {"discord_user_id": "3", "status": "Checked In"}, {"discord_user_id": "4", "status": "Registered"},
        ]})
        result = await roles.sync_tournament_roles(guild, api)
        role = guild.role_list[999]
        self.assertTrue(result.created)
        guild.create_role.assert_awaited_once()
        self.assertIn(("set_role", {"discord_role_id": "999", "tournament_id": "oo"}), calls)
        self.assertIn(role, stays.roles)
        self.assertIn(role, newcomer.roles)
        self.assertNotIn(role, leaves.roles)
        self.assertEqual((result.have, result.added, result.removed, result.not_in_server), (2, 2, 0, 1))
        self.assertIn("2 registered player(s) have the role", result.text())

    async def test_existing_role_is_reused_and_withdrawn_players_lose_it(self):
        role = FakeRole(555)
        gone = FakeMember(2, [role])
        guild = FakeGuild([gone], [role])
        api, _ = api_with({"tournament_id": "oo", "name": "Oliebollen Open", "discord_role_id": "555", "players": [
            {"discord_user_id": "2", "status": "Withdrawn"}]})
        result = await roles.sync_tournament_roles(guild, api)
        guild.create_role.assert_not_awaited()
        self.assertEqual(result.removed, 1)
        self.assertNotIn(role, gone.roles)

    async def test_hidden_practice_run_gets_no_role(self):
        guild = FakeGuild([FakeMember(1)])
        api, _ = api_with({"name": "Test", "hidden": True, "players": [{"discord_user_id": "1", "status": "Registered"}]})
        result = await roles.sync_tournament_roles(guild, api)
        guild.create_role.assert_not_awaited()
        self.assertIn("Hidden", result.skipped)

    async def test_single_player_update_after_unregister(self):
        role = FakeRole(555)
        member = FakeMember(7, [role])
        guild = FakeGuild([member], [role])
        await roles.apply_registration_role(guild, MagicMock(), 7, {"status": "Withdrawn", "discord_role_id": "555"})
        self.assertNotIn(role, member.roles)
        await roles.apply_registration_role(guild, MagicMock(), 7, {"status": "Registered", "discord_role_id": "555"})
        self.assertIn(role, member.roles)


if __name__ == "__main__":
    unittest.main()
