import unittest
from datetime import datetime, timedelta, timezone

from league_bot.announcements import HIDDEN_PREFIX, RESULTS_ONLY, announcements, baseline, is_hidden, kinds_for, next_opponent, results_text

NOW = datetime(2026, 11, 5, 19, 0, tzinfo=timezone.utc)


def match(match_id, one, two, **extra):
    return {"match_id": match_id, "player1": one, "player2": two, "round": "Semifinal", "best_of": 3, **extra}


class AnnouncementTests(unittest.TestCase):
    def test_baseline_never_repeats_what_already_happened(self):
        matches = [
            match("M1", "Anna", "Bas", highlighted=True, admin_released=True, status="Live"),
            match("M2", "Cor", "Eva", status="Complete", winner="Eva", series_score="1-2"),
        ]
        messages, _ = announcements(baseline(matches, NOW), matches, NOW)
        self.assertEqual(messages, [])

    def test_stream_result_and_reminder_each_once(self):
        start = (NOW + timedelta(minutes=10)).isoformat()
        before = [
            match("M1", "Anna", "Bas", highlighted=True, status="Waiting for broadcast"),
            match("M2", "Cor", "Eva", status="Live", series_score="1-1"),
            match("M3", "Dirk", "Fien", status="Waiting for players", scheduled_at=(NOW + timedelta(hours=2)).isoformat()),
            match("F", "Anna", "TBD", round="Final"),
        ]
        state = baseline(before, NOW)
        after = [
            match("M1", "Anna", "Bas", highlighted=True, admin_released=True, status="Ready to start", stream_url="https://twitch.tv/geonederland"),
            match("M2", "Cor", "Eva", status="Complete", winner="Eva", series_score="1-2"),
            match("M3", "Dirk", "Fien", status="Waiting for players", scheduled_at=start),
            match("F", "Anna", "Eva", round="Final"),
        ]
        messages, state = announcements(state, after, NOW)
        self.assertEqual(len(messages), 3)
        self.assertIn("**Now on stream:** Anna vs Bas (Semifinal, best of 3)", messages[0])
        self.assertIn("<https://twitch.tv/geonederland>", messages[0])
        self.assertEqual(messages[1], "**Result:** **Eva** beats Cor 2-1 (Semifinal). Next up for Eva: Anna.")
        self.assertTrue(messages[2].startswith("**Starting soon:** Dirk vs Fien"))
        again, _ = announcements(state, after, NOW)
        self.assertEqual(again, [], "every moment only once")

    def test_new_tiebreak_is_announced_once(self):
        before = [match("g-GA-S1-M1", "Anna", "Bas", round="Group A", status="Live")]
        state = baseline(before, NOW)
        after = before + [match("g-GA-T1-M1", "Anna", "Bas", round="Group A", best_of=1, status="Waiting for players")]
        messages, state = announcements(state, after, NOW, kinds=RESULTS_ONLY)
        self.assertEqual(messages, ["**Tiebreak in Group A:** Anna vs Bas (best of 1)."])
        self.assertEqual(announcements(state, after, NOW)[0], [])
        self.assertEqual(announcements(baseline(after, NOW), after, NOW)[0], [])

    def test_results_only_skips_reminders_and_schedule_updates_for_good(self):
        scheduled = NOW + timedelta(minutes=40)
        before = [
            match("M1", "Anna", "Bas", highlighted=True, status="Waiting for broadcast"),
            match("M2", "Cor", "Eva", status="Live", series_score="1-1"),
            match("M3", "Dirk", "Fien", status="Waiting for players", scheduled_at=scheduled.isoformat()),
        ]
        state = baseline(before, NOW)
        after = [
            match("M1", "Anna", "Bas", highlighted=True, admin_released=True, status="Ready to start"),
            match("M2", "Cor", "Eva", status="Complete", winner="Eva", series_score="1-2"),
            match("M3", "Dirk", "Fien", status="Waiting for players", scheduled_at=scheduled.isoformat(),
                  expected_at=(NOW + timedelta(minutes=10)).isoformat()),
        ]
        messages, state = announcements(state, after, NOW, kinds=RESULTS_ONLY)
        self.assertEqual(len(messages), 2)
        self.assertTrue(messages[0].startswith("**Now on stream:**"))
        self.assertTrue(messages[1].startswith("**Result:**"))
        again, _ = announcements(state, after, NOW)
        self.assertEqual(again, [], "switching back to all messages does not post the skipped ones later")

    def test_mode_names(self):
        self.assertEqual(kinds_for("results"), RESULTS_ONLY)
        self.assertEqual(kinds_for("all"), kinds_for(None))
        self.assertEqual(kinds_for("nonsense"), kinds_for("all"))

    def test_schedule_shift_from_the_broadcast_once_per_shift(self):
        scheduled = NOW + timedelta(hours=1)
        before = [match("M1", "Anna", "Bas", status="Waiting for players", scheduled_at=scheduled.isoformat())]
        state = baseline(before, NOW)
        # Running 5 minutes late: not worth a message.
        small = [match("M1", "Anna", "Bas", status="Waiting for players", scheduled_at=scheduled.isoformat(), expected_at=(scheduled + timedelta(minutes=5)).isoformat())]
        messages, state = announcements(state, small, NOW)
        self.assertEqual(messages, [])
        late = scheduled + timedelta(minutes=25)
        after = [match("M1", "Anna", "Bas", status="Waiting for players", scheduled_at=scheduled.isoformat(), expected_at=late.isoformat())]
        messages, state = announcements(state, after, NOW)
        self.assertEqual(messages, [f"**Schedule update:** Anna vs Bas now starts later, around <t:{int(late.timestamp())}:t> (planned <t:{int(scheduled.timestamp())}:t>)."])
        nudge = [match("M1", "Anna", "Bas", status="Waiting for players", scheduled_at=scheduled.isoformat(), expected_at=(late + timedelta(minutes=4)).isoformat())]
        self.assertEqual(announcements(state, nudge, NOW)[0], [], "a few minutes more: no new message")
        later = late + timedelta(minutes=15)
        more = [match("M1", "Anna", "Bas", status="Waiting for players", scheduled_at=scheduled.isoformat(), expected_at=later.isoformat())]
        messages, state = announcements(state, more, NOW)
        self.assertEqual(len(messages), 1, "another 10+ minutes: tell again")
        # The reminder follows the expected time, not the schedule.
        at_old_time = scheduled - timedelta(minutes=10)
        self.assertEqual([m for m in announcements(state, more, at_old_time)[0] if "Starting soon" in m], [])
        near = later - timedelta(minutes=10)
        self.assertTrue(any(m.startswith("**Starting soon:** Anna vs Bas") for m in announcements(state, more, near)[0]))
        self.assertEqual(announcements(baseline(more, NOW), more, NOW)[0], [], "a restart does not repeat the shift")

    def test_no_mentions_or_party_links(self):
        after = [match("M1", "@everyone", "Bas", highlighted=True, admin_released=True, party_url="https://www.geoguessr.com/party/x")]
        messages, _ = announcements({}, after, NOW)
        self.assertNotIn("geoguessr.com/party", "".join(messages))

    def test_next_opponent_and_results_text(self):
        matches = [
            match("M1", "Anna", "Bas", status="Complete", winner="Anna", series_score="2-0"),
            match("F", "Anna", "TBD"),
        ]
        self.assertEqual(next_opponent(matches, "Anna", "M1"), "")
        self.assertEqual(results_text(matches, "Cup"), "**Cup**\nSemifinal: **Anna** 2-0 Bas")
        self.assertEqual(results_text([]), "No completed matches yet.")

    def test_hidden_tournament(self):
        self.assertTrue(is_hidden({"Visibility": "Hidden"}))
        self.assertTrue(is_hidden({"Visibility": " hidden "}))
        self.assertFalse(is_hidden({"Visibility": "Public"}))
        self.assertFalse(is_hidden({"Visibility": ""}))
        self.assertFalse(is_hidden({}))
        self.assertFalse(is_hidden(None))
        self.assertIn("Hidden tournament", HIDDEN_PREFIX)


if __name__ == "__main__":
    unittest.main()
