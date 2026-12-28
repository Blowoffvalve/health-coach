"""Each person's own preferences, the same in every circle: text or voice, quiet hours, and how often a digest comes (#77)."""
import unittest
from datetime import datetime, timezone

from coach.store import Preferences
from tests.harness import Browser
from tests.test_setup_pages import Pages

MINE = "/people/mine/preferences"


class PersonalTests(Pages):
    def prefers(self, person):
        return self.coach.store.preferences(person)

    def picked(self, page, name):
        return page.find(f'type="radio" name="{name}" value="([^"]*)" checked')

    def test_owners_start_with_voice_and_caregivers_with_text(self):
        self.assertEqual((self.prefers(self.owner).voice, self.prefers(self.sade_id).voice), (True, False))
        self.assertEqual(self.picked(self.folake.get(MINE), "voice"), "1")
        self.assertEqual(self.picked(self.sade.get("/preferences"), "voice"), "0")

    def test_the_owner_sets_theirs_in_the_app(self):
        page = self.folake.post(MINE, voice="0", quiet_start="22:00", quiet_end="07:00")
        self.assertEqual(page.path, "/")
        prefers = self.prefers(self.owner)
        self.assertEqual((prefers.voice, prefers.quiet_start, prefers.quiet_end), (False, "22:00", "07:00"))
        page = self.folake.get(MINE)
        self.assertEqual(self.picked(page, "voice"), "0")
        self.assertIn('name="quiet_start" value="22:00"', page.html)
        # Nobody else is told: it isn't a setting of the circle.
        self.assertEqual(self.record(), [])

    def test_an_owner_who_cares_for_nobody_isnt_asked_about_summaries_and_alerts(self):
        page = self.folake.get(MINE)
        self.assertNotIn('name="cadence"', page.html)
        self.assertNotIn("Alerts", page.text)

    def test_the_owner_reads_what_speaks_and_how_medicines_treat_quiet_hours(self):
        text = self.folake.get(MINE).text
        self.assertNotIn("Nothing speaks yet", text + self.sade.get("/preferences").text)
        self.assertIn("only medicine reminders speak", text)
        self.assertIn("A medicine due in them makes a sound only if whoever added it said it may", text)
        self.assertIn("Your other reminders don’t follow them", text)

    def test_a_caregiver_sets_theirs_in_the_browser(self):
        self.sade.post("/preferences", voice="1", quiet_start="", quiet_end="", cadence="weekly", zone="UTC")
        prefers = self.prefers(self.sade_id)
        self.assertEqual((prefers.voice, prefers.digest_cadence), (True, "weekly"))

    def test_nobody_can_change_someone_elses(self):
        path = f"{self.at}/preferences"
        self.assertEqual((self.sade.get(path).status, self.sade.post(path, voice="0").status), (403, 403))
        self.assertTrue(self.prefers(self.owner).voice)
        self.assertEqual(Browser(self.s).get(MINE).status, 401)

    def test_someone_in_several_circles_sets_them_once(self):
        """Sade cares for two people and has a circle of her own: her app and her browser show the same."""
        other, own = self.coach.new_circle("Bola"), self.coach.new_circle(owner=self.sade_id)
        self.coach.add_caregiver(other, self.sade_id, "Sade")
        self.coach.allow_caregiver(other, self.sade_id)
        app = self.app(self.token(self.sade_id))
        self.s.agree(own)
        self.assertEqual(self.picked(app.get(MINE), "voice"), "1")
        app.post(MINE, voice="0", quiet_start="21:00", quiet_end="06:00", cadence="few_days", **{f"wake{other}": "1"})
        page = self.sade.get("/preferences")
        self.assertEqual((self.picked(page, "voice"), self.picked(page, "cadence")), ("0", "few_days"))
        self.assertIn('name="quiet_end" value="06:00"', page.html)
        self.assertEqual([self.coach.store.caregiver(c, self.sade_id).wake_me for c in (self.circle, other)], [False, True])

    def test_the_browser_says_where_an_owner_is_until_they_have_a_phone(self):
        self.coach.new_circle(owner=self.sade_id)
        form = {"voice": "0", "quiet_start": "22:00", "quiet_end": "07:00", "cadence": "daily"}
        self.sade.post("/preferences", **form, zone="America/New_York")
        self.assertEqual(self.prefers(self.sade_id).time_zone, "America/New_York")
        self.token(self.sade_id)
        self.sade.post("/preferences", **form, zone="Africa/Lagos")
        self.assertEqual(self.prefers(self.sade_id).time_zone, "America/New_York")

    def test_turning_on_alerts_chooses_nothing(self):
        self.sade.post("/get-alerts", endpoint="https://fcm.googleapis.com/fcm/send/abc", zone="UTC")
        self.coach.new_circle(owner=self.sade_id)
        self.assertTrue(self.prefers(self.sade_id).voice)

    def test_a_choice_stays_when_a_caregiver_gets_a_circle(self):
        # Text is what a caregiver has anyway, but now they have said so.
        self.sade.post("/preferences", voice="0", quiet_start="", quiet_end="", cadence="daily", zone="UTC")
        self.coach.new_circle(owner=self.sade_id)
        self.assertFalse(self.prefers(self.sade_id).voice)

    def test_anything_else_is_refused_and_changes_nothing(self):
        before = self.prefers(self.owner)
        for wrong in ({"voice": "loud"}, {"voice": "0", "quiet_start": "22:00"}, {"voice": "0", "quiet_start": "7", "quiet_end": "8"}):
            page = self.folake.post(MINE, **wrong)
            self.assertEqual(page.status, 400, wrong)
        self.assertEqual(self.prefers(self.owner), before)

    def test_the_owner_finds_them_in_a_browser_too(self):
        browser = self.browser(self.owner)
        self.assertIn(f'href="{self.at}/preferences"', browser.get(self.at).html)
        self.assertEqual(browser.post(f"{self.at}/preferences", voice="0", quiet_start="", quiet_end="").path, self.at)
        self.assertNotIn("/preferences", self.sade.get(self.at).html)


class QuietHoursTests(unittest.TestCase):
    """New York goes to summer time on 14 March 2027 (2:00 is 3:00) and back on 7 November (2:00 is 1:00 again)."""

    def quiet(self, start, end, *utc, zone="America/New_York"):
        return Preferences(zone, start, end, "daily", False).is_quiet(datetime(*utc, tzinfo=timezone.utc))

    def test_they_are_the_same_hours_on_the_clock_all_year(self):
        for month, day, offset in ((1, 10, 5), (3, 13, 5), (3, 15, 4), (7, 1, 4), (11, 6, 4), (11, 8, 5)):
            for hour, minute, quiet in ((6, 59, True), (7, 0, False), (12, 0, False)):
                self.assertEqual(self.quiet("22:00", "07:00", 2027, month, day, hour + offset, minute), quiet, (month, day, hour))

    def test_they_end_on_time_the_night_the_clocks_change(self):
        for day, ends in (((2027, 3, 14), 11), ((2027, 11, 7), 12)):
            self.assertTrue(self.quiet("22:00", "07:00", *day, ends - 1, 59))
            self.assertFalse(self.quiet("22:00", "07:00", *day, ends, 0))

    def test_an_end_the_clock_skips_is_when_it_jumps(self):
        self.assertTrue(self.quiet("22:00", "02:30", 2027, 3, 14, 6, 59))
        self.assertFalse(self.quiet("22:00", "02:30", 2027, 3, 14, 7, 0))

    def test_once_begun_they_dont_break_off_while_an_hour_repeats(self):
        self.assertFalse(self.quiet("01:30", "07:00", 2027, 11, 7, 5, 29))
        for hour, minute in ((5, 30), (6, 0), (6, 29), (6, 30), (11, 59)):
            self.assertTrue(self.quiet("01:30", "07:00", 2027, 11, 7, hour, minute), (hour, minute))

    def test_once_over_they_dont_start_again_while_an_hour_repeats(self):
        for start, end in (("22:00", "01:30"), ("01:10", "01:30")):
            self.assertTrue(self.quiet(start, end, 2027, 11, 7, 5, 29))
            for hour, minute in ((5, 30), (6, 0), (6, 15), (6, 29), (6, 30), (7, 0)):
                self.assertFalse(self.quiet(start, end, 2027, 11, 7, hour, minute), (start, hour, minute))

    def test_the_same_moment_can_be_night_for_one_and_day_for_another(self):
        self.assertTrue(self.quiet("22:00", "07:00", 2027, 7, 1, 3))
        self.assertTrue(self.quiet("22:00", "07:00", 2027, 7, 1, 3, zone="Africa/Lagos"))
        self.assertFalse(self.quiet("22:00", "07:00", 2027, 7, 1, 8, zone="Africa/Lagos"))

    def test_in_the_daytime_and_none(self):
        for hour, quiet in ((16, False), (17, True), (18, True), (19, False)):
            self.assertEqual(self.quiet("13:00", "15:00", 2027, 7, 1, hour), quiet, hour)
        self.assertFalse(self.quiet(None, None, 2027, 7, 1, 3))


if __name__ == "__main__":
    unittest.main()
