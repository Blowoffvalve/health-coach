"""Time zones (#93): caregivers say where they are, and each side sees the other's local time."""
import json
import re
import unittest
from datetime import datetime, timedelta, timezone

from coach import local_time
from coach.blood_pressure_pages import BLOOD_PRESSURE_ROUTES
from coach.copy_pages import COPY_ROUTES
from coach.first_up_pages import FIRST_UP_ROUTES
from coach.lab_pages import LAB_ROUTES
from coach.medicine_pages import MEDICINE_ROUTES
from coach.overview_pages import OVERVIEW_ROUTES
from coach.store import OWNS
from coach.web import PEOPLE_ROUTES
from tests.harness import PHONE, Browser, steps
from tests.test_blood_pressure import Pressure
from tests.test_medicines import Medicines
from tests.test_missed_doses import FCM, Missed
from tests.test_not_up import NotUp
from tests.test_setup_pages import Pages

NY, CHICAGO, LONDON, LAGOS, PARIS, SYDNEY = "America/New_York", "America/Chicago", "Europe/London", "Africa/Lagos", "Europe/Paris", "Australia/Sydney"
WINTER, SUMMER = datetime(2027, 1, 14, 1, 10, tzinfo=timezone.utc), datetime(2027, 7, 14, 1, 10, tzinfo=timezone.utc)
# What a page never says: how far apart they are, or where the other one is.
PLACES = re.compile(r"(?i)new.york|london|lagos|sydney|chicago|time zone|\bhours? (ahead|behind)|turned off|hidden")


class RuleTests(unittest.TestCase):
    def test_the_same_goes_by_the_clock_now(self):
        self.assertTrue(local_time.is_same_now(LAGOS, PARIS, WINTER))
        self.assertFalse(local_time.is_same_now(LAGOS, PARIS, SUMMER))
        self.assertFalse(local_time.is_same_all_year(LAGOS, PARIS, WINTER))
        self.assertTrue(local_time.is_same_all_year(NY, "America/Toronto", WINTER))

    def test_browsers_old_names_are_read_as_the_new_ones(self):
        self.assertEqual((local_time.known("Asia/Calcutta"), local_time.known(NY)), ("Asia/Kolkata", NY))
        for wrong in ("", "Mars/Base", "../etc/passwd", "/etc/passwd", "a\0b", "x" * 3000):
            self.assertIsNone(local_time.known(wrong), wrong)

    def test_every_zone_can_be_chosen_once(self):
        cities = [local_time.city(z) for z in local_time.choices()]
        self.assertGreater(len(cities), 400)
        self.assertEqual(len(cities), len(set(cities)))
        for zone in (*local_time.COMMON, *local_time.ALSO, *local_time.OLD.values()):
            self.assertIn(zone, local_time.choices())

    def test_another_day_is_named(self):
        self.assertEqual(local_time.with_day(SYDNEY, NY, WINTER), "12:10 pm tomorrow")
        self.assertEqual(local_time.with_day(NY, SYDNEY, WINTER), "8:10 pm yesterday")
        self.assertEqual(local_time.with_day(LAGOS, LONDON, WINTER), "2:10 am")


class Zones(Pages):
    """Folake is in Lagos, where it is 4 pm on Tuesday; Sade calls her Mum."""

    def setUp(self):
        super().setUp()
        self.store = self.coach.store
        self.coach.circle(self.circle).data.time_zone = LAGOS

    def zone(self, person=None):
        return self.store.preferences(person or self.sade_id).time_zone

    def unasked(self, zone="UTC"):
        """Sade joined before anyone was asked; `zone`: what her browser said then."""
        with self.store.transaction() as db:
            db.execute("UPDATE person SET time_zone = ?, time_zone_confirmed = 0 WHERE id = ?", (zone, self.sade_id))

    def visits_from(self, zone, browser=None):
        """Her browser says it is there, as the page's script does."""
        (browser or self.sade).cookies["coach_zone"] = zone

    def buttons(self, page):
        return [t for t in re.findall(r'<button class="b[^>]*>(.*?)</button>', page.html)]


class JoinTests(Zones):
    def setUp(self):
        super().setUp()
        self.guest = Browser(self.s)
        self.visits_from(CHICAGO, self.guest)
        self.page = self.guest.post("/join/" + self.coach.access.invite(self.circle, "Amara", False), name="Amara")
        self.amara = max(person for person, _ in self.store.accounts())

    def test_on_a_computer_it_is_the_browser_that_has_a_time(self):
        self.guest.agent = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36"
        self.assertIn("This browser is on Chicago time. Your quiet hours go by it.", self.guest.get("/time").text)

    def test_until_they_answer_their_preferences_say_it_isnt_set(self):
        self.coach.access.let_in(self.circle, self.amara, self.owner)
        self.assertIn("Your time zone Not set yet. Tap to set it", self.guest.get("/preferences").text)

    def test_they_are_asked_whether_it_is_the_time_there(self):
        self.assertEqual(self.page.path, "/time")
        for said in ("Is it 9 am where you are?", "Your phone is on Chicago time. Your quiet hours go by it.",
                     "Folake sees what time it is for you, so they can pick a good moment to call. They don’t see where you are."):
            self.assertIn(said, self.page.text)
        self.assertRegex(self.page.html, 'name="show_time" value="1" checked')
        self.assertEqual(self.zone(self.amara), "UTC")
        page = self.guest.post("/time", answer="yes", zone=CHICAGO, asked="1", show_time="1")
        self.assertIn("Waiting for Folake", page.text)
        self.assertNotIn("Is it", page.text)
        self.assertEqual((self.zone(self.amara), self.store.own_time(self.amara).is_shown), (CHICAGO, True))

    def test_they_choose_another_and_what_they_ticked_goes_along(self):
        page = self.guest.post("/time", answer="other", zone=CHICAGO, asked="1")
        self.assertIn("Where are you?", page.text)
        self.assertFalse(self.store.own_time(self.amara).is_known)
        self.assertRegex(page.html, f'value="{CHICAGO}" checked')
        self.assertIn("New York It’s 10 am there. Also Atlanta, Boston, Miami and Washington", page.text)
        self.assertIn("Sydney It’s 2 am there tomorrow", page.text)
        page = self.guest.post("/time/pick", zone=NY, show=page.find('name="show" value="(.)"'))
        self.assertIn("Waiting for Folake", page.text)
        own = self.store.own_time(self.amara)
        self.assertEqual((own.zone, own.is_confirmed, own.is_shown), (NY, True, False))
        # They know where their browser is, so it doesn't ask.
        self.assertNotIn("Are you on", page.text)

    def test_without_an_answer_it_is_asked_on_the_first_page(self):
        self.assertIn("Is it 9 am where you are?", self.guest.get("/").text)

    def test_someone_who_said_so_before_isnt_asked_for_another_circle(self):
        self.store.set_time_zone(self.sade_id, NY)
        page = self.sade.post("/join/" + self.coach.access.invite(self.coach.new_circle("Bola"), "Sade", False), name="Sade")
        self.assertEqual(page.path, "/")
        self.assertNotIn("where you are", page.text)

    def test_nobody_else_has_these_pages(self):
        owner = self.browser(self.owner)
        for path in ("/time", "/time/pick"):
            self.assertEqual((Browser(self.s).get(path).status, owner.get(path).status, owner.post(path, zone=NY, answer="yes").status), (401, 404, 404))
        self.assertEqual(self.zone(self.owner), LAGOS)
        for wrong in ({"zone": "Mars/Base", "answer": "yes"}, {"zone": NY, "answer": "maybe"}, {}):
            self.assertEqual(self.guest.post("/time", **wrong).status, 400)
        self.assertEqual(self.guest.post("/time/pick", zone="x").status, 400)


class EarlierTests(Zones):
    def test_they_are_asked_once_on_their_page(self):
        self.unasked(LONDON)
        self.assertNotIn("where you are", self.sade.get("/").text)  # until the script has said where the browser is
        self.visits_from(NY)
        page = self.sade.get("/")
        self.assertIn("Is it 10 am where you are?", page.text)
        self.assertIn("Mum sees what time it is for you", page.text)
        self.assertEqual(self.zone(), LONDON)
        page = self.sade.post("/time", answer="yes", zone=NY, asked="1", show_time="1")
        self.assertNotIn("Is it", page.text)
        self.assertEqual(self.zone(), NY)

    def test_until_then_nobody_goes_by_a_guess(self):
        self.unasked(NY)
        self.assertNotIn(" now", self.folake.get("/people/mine/who").text)
        # Nor is Mum's time left out because the guess is the same as hers.
        self.unasked(LAGOS)
        self.assertIn("It’s 4 pm on Tuesday where Mum is.", self.sade.get("/").text)


class MoveTests(Zones):
    def setUp(self):
        super().setUp()
        self.store.set_time_zone(self.sade_id, NY)

    def test_a_browser_elsewhere_asks_and_changes_nothing(self):
        self.visits_from(LONDON)
        page = self.sade.get("/")
        self.assertIn("Are you on London time now? It’s 3 pm there, and 10 am in New York. Your quiet hours go by New York time.", page.text)
        self.assertEqual(self.buttons(page)[:2], ["Yes, use London time", "No, keep New York time"])
        self.sade.post("/preferences", quiet_start="22:00", quiet_end="07:00", cadence="daily", asked="time", show_time="1", zone=LONDON)
        self.sade.post("/get-alerts", endpoint=FCM + "x", zone=LONDON)
        self.assertEqual(self.zone(), NY)
        self.sade.post("/time", answer="yes", zone=LONDON)
        self.assertEqual((self.zone(), self.store.own_time(self.sade_id).is_shown), (LONDON, True))
        self.assertNotIn("Are you on", self.sade.get("/").text)

    def test_yes_leaves_show_my_time_as_it_was(self):
        self.store.set_show_time(self.sade_id, False)
        self.sade.post("/time", answer="yes", zone=LONDON)
        self.assertFalse(self.store.own_time(self.sade_id).is_shown)

    def test_after_a_no_it_stays_away_until_yet_another_zone(self):
        self.visits_from(LONDON)
        page = self.sade.post("/time", answer="keep", zone=LONDON)
        self.assertNotIn("Are you on", page.text)
        self.assertEqual(self.zone(), NY)
        self.visits_from(NY)
        self.assertNotIn("Are you on", self.sade.get("/").text)
        self.visits_from(LONDON)
        self.assertNotIn("Are you on", self.sade.get("/").text)
        self.visits_from(SYDNEY)
        self.assertIn("Are you on Sydney time now? It’s 2 am there tomorrow, and 10 am in New York.", self.sade.get("/").text)

    def test_a_zone_with_the_same_clock_only_for_now_is_another_one(self):
        self.store.set_time_zone(self.sade_id, LAGOS)
        self.visits_from(PARIS)
        self.assertIn("Are you on Paris time now? It’s 4 pm in both now, but not all year.", self.sade.get("/").text)

    def test_one_with_the_same_clock_all_year_isnt(self):
        self.visits_from("America/Toronto")
        self.assertNotIn("Are you on", self.sade.get("/").text)

    def test_an_owner_whose_phone_keeps_it_right_isnt_asked(self):
        own = self.s.agree(self.coach.new_circle(owner=self.sade_id))
        app = self.app(self.token(self.sade_id))
        self.unasked(NY)
        self.visits_from(LONDON)
        self.assertNotRegex(self.sade.get("/").text, "Are you on|Is it")
        self.assertEqual(self.sade.get("/time").path, "/")
        self.sade.post("/time/pick", zone=LONDON)
        self.sade.post("/time", answer="yes", zone=LONDON)
        self.assertEqual(self.zone(), NY)
        for page in (self.sade.get("/preferences"), app.get("/people/mine/preferences")):
            self.assertIn("Show my time", page.text)
            self.assertNotIn("New York", page.text)
        # Owners see their time, as the phone says it.
        self.assertIn("It’s 10 am for zz-alias now", self.folake.get("/people/mine/who").text)
        app.post("/people/mine/preferences", voice="1", cadence="daily", asked="time")
        self.assertNotIn(" now", self.folake.get("/people/mine/who").text)
        self.assertEqual(own, self.store.own_circle(self.sade_id))


    def test_a_new_phone_that_hasnt_said_where_it_is_yet_is_no_zone(self):
        self.unasked()
        self.coach.new_circle(owner=self.sade_id)
        self.token(self.sade_id)
        self.assertNotIn(" now", self.folake.get("/people/mine/who").text)


class PreferencesTests(Zones):
    def test_the_zone_and_show_my_time_are_set_there(self):
        self.store.set_time_zone(self.sade_id, NY)
        page = self.sade.get("/preferences")
        for said in ("Your time New York time It’s 10 am now. Tap to change", "The people whose data you see can see what time it is for you.", "In your time, not theirs."):
            self.assertIn(said, page.text)
        page = self.sade.get("/time/pick")
        self.assertIn("My preferences", page.text)
        page = self.sade.post("/time/pick", zone=SYDNEY)
        self.assertEqual((page.path, self.zone()), ("/preferences", SYDNEY))

    def test_a_page_from_before_doesnt_switch_show_my_time_off(self):
        self.sade.post("/preferences", quiet_start="", quiet_end="", cadence="daily", zone="UTC")
        self.assertTrue(self.store.own_time(self.sade_id).is_shown)
        self.sade.post("/preferences", quiet_start="", quiet_end="", cadence="daily", asked="time")
        self.assertFalse(self.store.own_time(self.sade_id).is_shown)

    def test_an_owner_who_cares_for_nobody_isnt_asked(self):
        self.assertNotIn("Show my time", self.folake.get("/people/mine/preferences").text)

    def test_quiet_hours_follow_the_zone_they_confirmed_when_either_clock_changes(self):
        """New York changes on 14 March 2027, Europe two weeks later, Lagos never."""
        self.sade.post("/time/pick", zone=NY)
        self.sade.post("/preferences", quiet_start="22:00", quiet_end="07:00", cadence="daily")
        prefers, at = self.store.preferences(self.sade_id), lambda *utc: datetime(*utc, tzinfo=timezone.utc)
        for day, ends in ((13, 12), (15, 11), (29, 11)):
            self.assertTrue(prefers.is_quiet(at(2027, 3, day, ends - 1, 59)))
            self.assertFalse(prefers.is_quiet(at(2027, 3, day, ends)))


class OwnersTimeTests(Zones):
    def test_a_caregiver_sees_it_when_it_isnt_the_same(self):
        self.store.set_time_zone(self.sade_id, NY)
        self.assertIn("Mum It’s 4 pm where Mum is. No alerts. Open Mum", self.sade.get("/").text)
        page = self.sade.get(self.at)
        self.assertIn("It’s 4 pm where Mum is. Times on this page are where Mum is.", page.text)
        self.assertNotRegex(page.text + self.sade.get("/").text, PLACES)
        self.s.clock.now = self.s.clock.now.replace(hour=1)
        self.assertIn("It’s 2 am on Tuesday where Mum is.", self.sade.get("/").text)

    def test_nothing_is_added_when_it_is(self):
        self.store.set_time_zone(self.sade_id, PARIS)
        self.assertNotIn("where Mum is", self.sade.get("/").text + self.sade.get(self.at).text)
        self.s.clock.now = datetime(2027, 1, 3, 15, tzinfo=timezone.utc)
        self.assertNotIn("where Mum is", self.sade.get("/").text)
        # The same two places in summer.
        self.sade = self.browser(self.sade_id)
        self.s.clock.now = datetime(2027, 1, 20, 15, tzinfo=timezone.utc)
        self.assertTrue(self.coach.circle(self.circle).apart(self.sade_id).is_same)
        self.s.clock.now = datetime(2027, 7, 1, 15, tzinfo=timezone.utc)
        self.assertFalse(self.coach.circle(self.circle).apart(self.sade_id).is_same)

    def test_a_phone_that_never_said_where_it_is_gives_no_time(self):
        self.store.set_time_zone(self.sade_id, NY)
        self.coach.circle(self.circle).data.time_zone = "UTC"
        self.assertNotIn("where Mum is", self.sade.get("/").text)
        self.assertNotIn(" now", self.folake.get("/people/mine/who").text)

    def test_the_owner_reads_nothing_about_their_own_time(self):
        self.assertNotIn("where Folake is", self.folake.get(self.at).text)

    def test_what_they_are_told_says_whose_times_it_has(self):
        self.store.set_time_zone(self.sade_id, NY)
        self.store.tell(self.circle, self.sade_id, "Mum was up at 7 am {2026-12-08}.", self.s.clock.now)
        self.store.tell(self.circle, self.sade_id, "Mum’s app has moved to a new phone.", self.s.clock.now)
        self.assertEqual(self.sade.get("/").text.count("Times are where Mum is."), 1)

    def told(self, zone):
        self.store.set_time_zone(self.sade_id, zone)
        return self.sade.get("/").text

    def test_what_they_are_told_names_the_day_when_it_is_another_one(self):
        """It is Tuesday for Mum."""
        self.store.tell(self.circle, self.sade_id, "Mum was up at 10:45 am {on 2026-12-08}.", self.s.clock.now)
        self.store.tell(self.circle, self.sade_id, "Mum’s medicines {2026-12-07}: 1 of 2 taken.", self.s.clock.now)
        ahead = self.told("Pacific/Auckland")  # Wednesday
        self.s.clock.now = self.s.clock.now.replace(hour=1)
        behind = self.told(NY)  # Monday
        for text in (ahead, behind):
            self.assertIn("on Tuesday where Mum is.", text)
            self.assertIn("Mum was up at 10:45 am on Tuesday. Times are where Mum is.", text)
            self.assertIn("Mum’s medicines Monday: 1 of 2 taken.", text)
        for zone in (LONDON, LAGOS):  # Tuesday too, at another time and at the same
            text = self.told(zone)
            self.assertIn("Mum was up at 10:45 am today.", text)
            self.assertIn("Mum’s medicines yesterday: 1 of 2 taken.", text)


class CaregiversTimeTests(Zones):
    WHO = "/people/mine/who"

    def pages(self):
        return [self.folake.get(path).text for path in (self.WHO, f"{self.WHO}/{self.sade_id}")]

    def test_the_owner_sees_it_when_it_isnt_the_same(self):
        self.store.set_time_zone(self.sade_id, NY)
        for text in self.pages():
            self.assertIn("It’s 10 am for zz-alias now", text)
            self.assertNotRegex(text, PLACES)
        self.store.set_time_zone(self.sade_id, SYDNEY)
        self.assertIn("It’s 2 am tomorrow for zz-alias now", self.pages()[0])
        self.store.set_time_zone(self.sade_id, PARIS)
        self.assertNotIn(" now", " ".join(self.pages()))

    def test_switched_off_nothing_the_owners_phone_gets_has_it(self):
        self.store.set_time_zone(self.sade_id, "Asia/Kathmandu")  # 8:45 pm, which nothing else is
        self.assertIn("8:45 pm", self.pages()[0])
        self.sade.post("/preferences", quiet_start="", quiet_end="", cadence="daily", asked="time")
        self.coach.tick()
        got = [self.folake.get(f"/people/mine{path}").html for path in ("", "/who", f"/who/{self.sade_id}", f"/who/{self.sade_id}/stop", "/changes", "/preferences", "/features")]
        got += [json.dumps(self.ask(self.phone, "GET", path)[1]) for path in ("/today", "/consent", "/reminders", "/settings/changes", "/notifications", "/setup", "/profile")]
        self.assertNotRegex(" ".join(got), r"8:45|20:45|Kathmandu|Show my time")
        self.assertNotRegex(" ".join(self.pages()), PLACES)

    def test_someone_who_waits_shows_none(self):
        self.store.set_show_time(self.sade_id, False)
        person = self.caregiver(allowed=False)
        self.store.set_time_zone(person, NY)
        self.assertNotIn(" now", self.folake.get(self.WHO).text)


class AlertTests(Missed):
    """Mum hasn't answered 2 reminders at 8 pm, on Tuesday and Wednesday. It is 9 pm on Wednesday for her."""

    def setUp(self):
        super().setUp()
        self.miss_two()
        self.coach.circle(self.circle).data.time_zone = LONDON
        self.coach.store.set_time_zone(self.sade_id, NY)
        self.alert = f"{self.at}/missed"

    def at_night(self):
        """2:10 am on Thursday for Mum, 9:10 pm on Wednesday for Sade."""
        self.s.clock.now = self.s.clock.now.replace(hour=2, minute=10) + timedelta(days=1)

    def test_the_owners_time_is_on_the_alert_and_its_card(self):
        for page in (self.sade.get(self.alert), self.sade.get("/")):
            self.assertIn("It’s 9 pm where Mum is.", page.text)
            self.assertIn("yesterday at 8 pm and today at 8 pm", page.text)
            self.assertIn("Days and times are where Mum is.", page.text)
            self.assertNotIn("usually asleep", page.text)
        self.assertIn("It’s 9 pm where Mum is.", self.sade.get(self.at).text)

    def test_on_another_day_for_the_two_the_days_are_named(self):
        self.at_night()
        for page in (self.sade.get(self.alert), self.sade.get("/")):
            self.assertIn("Tuesday at 8 pm and Wednesday at 8 pm", page.text)
            self.assertIn("It’s 2:10 am on Thursday where Mum is. Mum is usually asleep until about 7 am.", page.text)
            self.assertNotIn("yesterday", page.text.split("I’ll check on the medicine")[0])
            self.assertLess(page.text.index("usually asleep"), page.text.index("I’ll check on the medicine"))
        # Set off on both: a card on the page, and a box on the alert's own card.
        self.assertIn('<div class="card"><strong>It’s 2:10 am', self.sade.get(self.alert).html)
        self.assertIn('<div class="box"><strong>It’s 2:10 am', self.sade.get("/").html)

    def test_the_night_goes_by_the_sleep_settings_also_without_another_time(self):
        self.at_night()
        self.assertIn("Grandma is usually asleep until about 7 am.", self.tayo.get(self.alert).text)
        self.assertNotIn("where Grandma is", self.tayo.get(self.alert).text)
        self.ask(self.phone, "PUT", "/settings/sleep", {"bedtime": "21:00", "wake": "05:30"})
        self.assertIn("until about 5:30 am", self.tayo.get(self.alert).text)
        self.s.clock.now = self.s.clock.now.replace(hour=5, minute=30)
        self.assertNotIn("usually asleep", self.tayo.get(self.alert).text)

    def test_moving_is_asked_below_the_alert_and_never_on_its_page(self):
        self.sade.cookies["coach_zone"] = SYDNEY
        text = self.sade.get("/").text
        self.assertLess(text.index("hasn’t answered"), text.index("Are you on Sydney time now?"))
        self.assertNotIn("Are you on", self.sade.get(self.alert).text + self.sade.get(self.at).text)
        with self.coach.store.transaction() as db:
            db.execute("UPDATE person SET time_zone_confirmed = 0")
        self.assertNotIn("Is it", self.sade.get(self.alert).text)

    def test_the_app_of_a_caregiver_with_a_circle_says_it_too(self):
        self.at_night()
        self.coach.circle(self.femi_circle).data.time_zone = NY
        [alert] = self.s.call("GET", "/alerts", token=self.femi_phone)[1]["alerts"] or [None]
        self.assertIn("It’s 2:10 am on Thursday where Aunty is.", alert["about"])
        self.assertIn("Aunty is usually asleep until about 7 am.", alert["about"])
        self.assertTrue(any("Wednesday at 8 pm" in line for line in alert["about"]))
        self.assertEqual(alert["about"][-1], "Days and times above are where Aunty is.")

    def test_since_when_someone_checks_is_said_in_the_owners_time(self):
        """An app from before `lines` shows it below `about` on its own phone's clock, and is told so."""
        self.coach.circle(self.femi_circle).data.time_zone = NY
        alert = lambda: self.s.call("GET", "/alerts", token=self.femi_phone)[1]["alerts"][0]
        last = lambda: alert()["about"][-1]
        self.reply("sade", "check")
        self.assertEqual(alert()["checking"]["since_said"], "9 pm where Aunty is")
        self.assertEqual(alert()["lines"][-1], "Days and times are where Aunty is.")
        self.assertEqual(alert()["lines"][:-1], alert()["about"][:-1])
        self.assertEqual(last(), "Days and times above are where Aunty is. The time below is yours.")
        # The web page has the owner's clock: checking since 9 pm in London, 4 pm in New York.
        text = self.femi.get(self.alert).text
        self.assertIn("is checking, since 9 pm where Aunty is.", text)
        self.assertIn("Days and times are where Aunty is.", text)
        self.reply("sade", "cant")
        self.reply("femi", "check")
        self.assertEqual(last(), "Days and times above are where Aunty is.")
        self.coach.circle(self.femi_circle).data.time_zone = LONDON
        self.assertNotIn("where Aunty is", " ".join(alert()["about"] + alert()["lines"]))
        self.assertEqual(alert()["checking"]["since_said"], "9 pm")


class HighAlertTests(Pressure):
    def test_it_has_the_time_and_not_that_they_are_usually_asleep(self):
        self.coach.store.set_time_zone(self.sade_id, NY)
        self.coach.circle(self.circle).data.time_zone = LONDON
        self.s.clock.now = self.s.clock.now.replace(hour=2, minute=10)
        self.watch(186, 112, timedelta(minutes=5))
        self.coach.circle(self.circle).data.time_zone = LONDON
        self.coach.tick()
        for text in (self.sade.get(f"{self.at}/very-high").text, self.sade.get("/").text):
            self.assertIn("Tuesday at 2:05 am, 5 minutes ago.", text)
            self.assertIn("It’s 2:10 am on Tuesday where Mum is.", text)
            self.assertNotIn("asleep", text)


    def test_no_alerts_isnt_said_to_someone_who_switched_this_kind_off(self):
        self.assertIn("Mum No alerts. Open Mum", self.sade.get("/").text)
        self.coach.store.set_alerts(self.circle, self.sade_id, high_pressure=False)
        self.watch(186, 112, timedelta(minutes=5))
        self.coach.tick()
        self.assertIsNotNone(self.coach.circle(self.circle).alerts.shown_to(self.sade_id, "high_pressure"))
        text = self.sade.get("/").text
        self.assertIn("Mum Open Mum", text)
        self.assertNotRegex(text, "Mum No alerts|pressure|186")

    def test_nor_when_everyone_did_so_that_there_is_no_alert(self):
        for c in self.coach.store.caregivers(self.circle):
            self.coach.store.set_alerts(self.circle, c.person_id, high_pressure=False)
        self.watch(186, 112, timedelta(minutes=5))
        self.coach.tick()
        self.assertIsNone(self.coach.circle(self.circle).alerts.shown_to(self.sade_id, "high_pressure"))
        self.assertIn("Mum Open Mum", self.sade.get("/").text)

    def test_once_someone_has_checked_it_is_said_again(self):
        self.coach.store.set_alerts(self.circle, self.sade_id, high_pressure=False)
        self.watch(186, 112, timedelta(minutes=5))
        self.coach.tick()
        alerts = self.coach.circle(self.circle).alerts
        other = next(c.person_id for c in self.coach.store.caregivers(self.circle) if c.person_id != self.sade_id)
        alerts.answer(alerts.shown_to(other, "high_pressure")["id"], other, "fine")
        self.assertIn("Mum No alerts. Open Mum", self.sade.get("/").text)


class NotUpAlertTests(NotUp):
    def test_no_alerts_isnt_said_to_someone_who_switched_this_kind_off(self):
        self.coach.store.set_not_up(self.circle, self.sade_id, False)
        self.pushes(8, 50)
        self.assertIn("Mum No alerts. Open Mum", self.sade.get("/").text)
        self.pushes(9, 10)
        self.assertIn("Mum Open Mum", self.sade.get("/").text)
        self.walk()
        self.coach.tick()
        self.assertIn("Mum No alerts. Open Mum", self.sade.get("/").text)

    def test_nor_when_everyone_did_so_that_there_is_no_alert(self):
        for c in self.coach.store.caregivers(self.circle):
            self.coach.store.set_not_up(self.circle, c.person_id, False)
        self.assertEqual(self.pushes(9, 10), [])
        self.assertIn("Mum Open Mum", self.sade.get("/").text)

    def test_it_says_the_time_once_and_names_the_day(self):
        self.assertEqual(self.pushes(9)[-1], ("09:00", ["sade"]))
        self.coach.circle(self.circle).data.time_zone = LONDON
        self.coach.store.set_time_zone(self.sade_id, "Pacific/Honolulu")
        for page in (self.sade.get(f"{self.at}/not-up"), self.sade.get("/")):
            self.assertEqual(page.text.count("It’s 9 am on Wednesday where Mum is."), 1)
            self.assertNotIn("usually asleep", page.text)



class EveryPageTests(Medicines):
    """Folake is in Lagos and Sade in Chicago. A new page with a time on it fails here until it says whose it is."""
    # Its only time is an example of a reminder.
    EXAMPLES = {"/reminders"}

    def setUp(self):
        super().setUp()
        self.sade.post(f"{self.at}/features", module="blood_pressure", on="1")
        self.ask(self.phone, "PUT", "/settings/sleep", {"bedtime": "23:00", "wake": "07:00", "zone": LAGOS})
        self.medicine = self.add().removeprefix(self.at)
        self.unchecked = self.draft("Lisinopril").path.removeprefix(self.at)
        self.coach.circle(self.circle).blood_pressure.add(self.sade_id, 138, 84, self.s.clock.now)
        self.sade.post(f"{self.at}/first-up/alert", hours="3", me="1")
        self.ask(self.phone, "POST", "/samples", {"zone": LAGOS, "samples": [
            steps("w", self.s.clock.now.replace(hour=7) - timedelta(days=1), 500, source=PHONE, offset=3600)]})
        self.coach.circle(self.circle).first_up.look()

    def with_a_time(self):
        """What each page with a time on it says, by its path."""
        found = {}
        for method, path, who, _ in PEOPLE_ROUTES + OVERVIEW_ROUTES + BLOOD_PRESSURE_ROUTES + FIRST_UP_ROUTES + MEDICINE_ROUTES + LAB_ROUTES + COPY_ROUTES:
            if method == "GET" and who != OWNS and path not in self.EXAMPLES:
                for n in "12" if "<id>" in path else "1":
                    page = self.sade.get(self.at + path.replace("<id>", n))
                    if page.status == 200 and re.search(r'[0-9] [ap]m\b|type="time"', page.html.split("<script>")[0]):
                        found[path] = page.text
        # What forms answer with: something to check, or the form again with what is wrong.
        days, at = {f"day{n}": "1" for n in range(1, 8)}, {"day": f"{self.s.clock.now - timedelta(days=1):%Y-%m-%d}", "time": "08:00"}
        for name, path, form in (
                ("print", "/copy/print", {}), ("same times", f"{self.medicine}/times", {"time1": "20:00", **days}),
                ("new times", f"{self.medicine}/times", {"time1": "08:00", **days}), ("wrong times", f"{self.medicine}/times", {"time1": "08:00"}),
                ("times not checked", f"{self.medicine}/times/confirm", {"time1": "08:00", **days}), ("lines not ticked", self.unchecked, {}),
                ("wrong medicine", "/medicines/add", {"name": "A", "amount": "many", "time1": "08:00"}), ("reading", "/blood-pressure/readings/add", {"systolic": "138", "diastolic": "84", **at}),
                ("wrong reading", "/blood-pressure/readings/add", {"systolic": "1", "diastolic": "84", **at}),
                ("wrong reminders", "/blood-pressure/reminders", {"on": "1", "time": ""})):
            page = self.sade.post(self.at + path, **form)
            self.assertEqual(page.path, self.at + path, name)
            self.assertRegex(page.html.split("<script>")[0], r'[0-9] [ap]m\b|type="time"', name)
            found[name] = page.text
        self.assertIn("These are the times it has now", found["same times"])
        return found

    def test_a_page_with_a_time_says_whose_it_is_when_the_clocks_differ(self):
        self.store_zone(CHICAGO)
        found = self.with_a_time()
        self.assertLessEqual({"", "/changes", "/first-up", "/medicines", "/medicines/<id>", "/medicines/<id>/check", "/blood-pressure/readings",
                              "/blood-pressure/readings/add", "/blood-pressure/readings/<id>/remove", "/blood-pressure/reminders"}, set(found))
        self.assertEqual([path for path, text in found.items() if not re.search("(?i)times?( on this page)?( are)? where (Mum|Folake) is", text)], [])

    def test_and_doesnt_when_they_dont(self):
        self.store_zone(PARIS)
        # The record of changes says it always.
        self.assertEqual([path for path, text in self.with_a_time().items() if re.search("where (Mum|Folake) is", text)], ["/changes"])

    def store_zone(self, zone):
        self.coach.store.set_time_zone(self.sade_id, zone)


if __name__ == "__main__":
    unittest.main()
