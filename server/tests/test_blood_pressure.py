"""Blood pressure (#155): what a device sends and what is typed in, the chart and target, and a very high reading."""
import io
import re
import unittest
import zipfile
from datetime import timedelta

from tests.harness import sample
from tests.test_missed_doses import Missed
from tests.test_setup_pages import Pages

SAMSUNG = "com.sec.android.app.shealth"
WORDS = r"(?i)hypertens|stroke|heart attack|crisis|danger|diagnos"


class Pressure(Pages):
    """Folake's circle with blood pressure on; it is Tuesday 8 December 2026, 15:00 there (UTC). Sade is her primary caregiver and calls her
    Mum; Tayo only sees."""

    def setUp(self):
        super().setUp()
        self.confirm(self.say("high_blood_pressure"), "blood_pressure", "medication")
        self.tayo = self.browser(self.caregiver(owner_alias="Aunty"))
        self.here = f"{self.at}/blood-pressure"

    def watch(self, upper, lower, ago=timedelta(), key=None, source=SAMSUNG):
        at = self.s.clock.now - ago
        status, body = self.ask(self.phone, "POST", "/samples", {"zone": "UTC", "samples": [
            sample("blood_pressure", key or f"b{at}", at, source=source, offset=0, systolic=upper, diastolic=lower)]})
        self.assertEqual(status, 200, body)

    def fields(self, page, action):
        """What the form that posts to `action` holds."""
        return dict(re.findall(r'name="(\w+)" value="([^"]*)"', page.find(rf'<form method="post" action="{self.here}/{action}">(.*?)</form>')))

    def type_in(self, upper, lower, who=None, **when):
        """Types a reading in; answers the page that asks to check it."""
        who = who or self.sade
        sent = {**self.fields(who.get(f"{self.here}/readings/add"), "readings/add"), "systolic": str(upper), "diastolic": str(lower), **when}
        return who.post(f"{self.here}/readings/add", **sent)

    def save(self, upper, lower, who=None, **when):
        page = self.type_in(upper, lower, who, **when)
        self.assertEqual(page.status, 200, page.text)
        return (who or self.sade).post(f"{self.here}/readings/save", **self.fields(page, "readings/save"))

    def readings(self, who=None):
        return re.findall(r"<strong>(\d+/\d+)</strong>", (who or self.sade).get(f"{self.here}/readings").html)


class ReadingTests(Pressure):
    def test_a_device_s_reading_shows_without_anyone_doing_anything(self):
        self.watch(138, 84, timedelta(hours=2))
        self.assertIn("138/84 Today, 1 pm. From Samsung Health", self.sade.get(f"{self.here}/readings").text)
        self.assertIn("Blood pressure 138/84 Today", self.sade.get(self.at).text)

    def test_nothing_is_stored_before_it_was_checked(self):
        page = self.type_in(138, 84)
        for said in ("Is this right?", "Systolic (the upper number): 138", "Diastolic (the lower number): 84", "Today, 3 pm"):
            self.assertIn(said, page.text)
        self.assertEqual(self.readings(), [])
        self.save(138, 84)
        self.assertEqual(self.readings(), ["138/84"])

    def test_correcting_keeps_what_was_typed(self):
        page = self.sade.post(f"{self.here}/readings/add", **self.fields(self.type_in(138, 84, time="09:30"), "readings/add"))
        fields = self.fields(page, "readings/add")
        self.assertEqual((fields["systolic"], fields["diastolic"], fields["time"]), ("138", "84", "09:30"))

    def test_what_can_t_be_right_is_sent_back_and_never_stored(self):
        for upper, lower, when, said in ((84, 138, {}, "larger"), (138, 138, {}, "larger"), ("", 84, {}, "both numbers"), ("a", 84, {}, "both numbers"),
                                         (999, 84, {}, "can’t be"), (138, 5, {}, "can’t be"), (138, 84, {"time": "15:01"}, "hasn’t come yet"),
                                         (138, 84, {"day": "2026-12-09"}, "hasn’t come yet"), (138, 84, {"day": "x"}, "Pick the day")):
            with self.subTest((upper, lower, when)):
                page = self.type_in(upper, lower, **when)
                self.assertEqual(page.status, 400)
                self.assertIn(said, page.text)
                sent = {"systolic": str(upper), "diastolic": str(lower), "day": "2026-12-08", "time": "15:00", **when}
                self.assertEqual(self.sade.post(f"{self.here}/readings/save", **sent).status, 400)
        self.assertEqual(self.readings(), [])

    def test_a_double_tap_stores_it_once(self):
        sent = self.fields(self.type_in(138, 84), "readings/save")
        for _ in range(2):
            self.sade.post(f"{self.here}/readings/save", **sent)
        self.assertEqual(self.readings(), ["138/84"])

    def test_each_says_who_typed_it_in(self):
        self.save(138, 84)
        self.save(131, 79, self.folake)
        texts = [who.get(f"{self.here}/readings").text for who in (self.sade, self.folake, self.tayo)]
        self.assertIn("Typed in by you", texts[0])
        self.assertIn("Typed in by Mum", texts[0])
        self.assertIn("Typed in by you", texts[1])
        self.assertIn("Typed in by Aunty", texts[2])

    def test_only_a_typed_one_can_be_removed(self):
        self.watch(140, 85, timedelta(hours=1))
        self.save(138, 84)
        links = re.findall(rf'{self.here}/readings/(\d+)/remove', self.sade.get(f"{self.here}/readings").html)
        self.assertEqual(links, ["1"])
        page = self.sade.get(f"{self.here}/readings/1/remove")
        self.assertIn("138/84", page.text)
        self.assertNotIn("doctor", page.text)
        self.assertEqual(page.buttons, [("xx", "Yes, remove it"), ("o", "No, keep it")])
        self.sade.post(f"{self.here}/readings/1/remove")
        self.assertEqual(self.readings(), ["140/85"])
        self.assertEqual(self.sade.post(f"{self.here}/readings/1/remove").status, 410)

    def test_a_caregiver_who_only_sees_can_t_add_or_change_anything(self):
        self.save(138, 84)
        self.assertEqual(self.readings(self.tayo), ["138/84"])
        text = self.tayo.get(f"{self.here}/readings").html + self.tayo.get(self.here).html
        for path in ("add", "remove", "target"):
            self.assertNotIn(f"/{path}", text)
        for path in ("readings/add", "readings/save", "readings/1/remove", "target"):
            self.assertEqual(self.tayo.post(f"{self.here}/{path}").status, 403, path)

    def test_the_time_is_the_owner_s_and_a_caregiver_elsewhere_is_told_so(self):
        self.ask(self.phone, "POST", "/samples", {"zone": "Africa/Lagos", "samples": []})
        self.coach.store.set_time_zone(self.sade_id, "America/Chicago")
        page = self.sade.get(f"{self.here}/readings/add")
        self.assertIn("This is the time where Mum is.", page.text)
        self.assertEqual(self.fields(page, "readings/add")["time"], "16:00")
        self.save(138, 84)
        self.assertIn("Today, 4 pm", self.sade.get(f"{self.here}/readings").text)
        self.coach.store.set_time_zone(self.sade_id, "Africa/Lagos")
        self.assertNotIn("where Mum is", self.sade.get(f"{self.here}/readings/add").text)

    def test_the_last_look_at_a_reading_says_whose_time_it_has(self):
        """Before it is saved, and before it is removed: 4 pm in Lagos is 9 am in Chicago."""
        self.ask(self.phone, "POST", "/samples", {"zone": "Africa/Lagos", "samples": []})
        self.save(138, 84)
        remove = f"{self.here}/readings/1/remove"
        self.coach.store.set_time_zone(self.sade_id, "America/Chicago")
        self.assertIn("Today, 4 pm This is the time where Mum is Yes, save it", self.type_in(150, 90).text)
        self.assertIn("138/84. Today, 4 pm. Typed in by you. This is the time where Mum is.", self.sade.get(remove).text)
        for who, zone in ((self.sade, "Africa/Lagos"), (self.sade, "Europe/Paris"), (self.folake, None)):
            if zone:
                self.coach.store.set_time_zone(self.sade_id, zone)
            for page in (self.type_in(150, 90, who), who.get(remove)):
                self.assertIn("Today, 4 pm", page.text)
                self.assertNotIn("the time where", page.text)

    def test_turned_off_it_is_gone_and_turned_on_again_it_is_all_there(self):
        self.save(138, 84)
        self.sade.post(f"{self.at}/features", module="blood_pressure", on="0")
        self.assertNotIn("Blood pressure", self.sade.get(self.at).text)
        for path in ("", "/readings", "/target", "/very-high"):
            self.assertEqual(self.sade.get(self.here + path).status, 410)
        self.assertEqual(self.sade.post(f"{self.here}/readings/save").status, 410)
        self.sade.post(f"{self.at}/features", module="blood_pressure", on="1")
        self.assertEqual(self.readings(), ["138/84"])

    def test_no_page_mentions_a_watch(self):
        self.watch(138, 84)
        for page in ("", "/readings", "/readings/add", "/target"):
            self.assertNotRegex(self.sade.get(self.here + page).text, r"(?i)\bwatch|\bband\b")

    def test_it_is_in_the_copy_to_print_and_the_files(self):
        self.save(138, 84)
        self.assertIn("Average 138 mmHg, from 1 day.", self.sade.post(f"{self.at}/copy/print").text)
        with zipfile.ZipFile(io.BytesIO(self.sade.post(f"{self.at}/copy/files").body)) as z:
            self.assertIn("138,84", z.read("blood pressure typed in.csv").decode())


class TargetTests(Pressure):
    def week(self):
        """138/84 on five days, 129/78 on one, and nothing on one."""
        for ago in range(1, 6):
            self.watch(138, 84, timedelta(days=ago))
        self.watch(129, 78, timedelta(hours=1))

    def set(self, upper, lower, who=None):
        return (who or self.sade).post(f"{self.here}/target", systolic=str(upper), diastolic=str(lower))

    def test_the_guideline_fills_it_in_but_compares_nothing_until_someone_confirms(self):
        self.week()
        fields = self.fields(self.sade.get(f"{self.here}/target"), "target")
        self.assertEqual((fields["systolic"], fields["diastolic"]), ("130", "80"))
        text = self.sade.get(self.here).text
        self.assertIn("Nobody has set a target yet", text)
        self.assertNotIn("Above", text + self.sade.get(self.at).text)
        self.assertNotIn('class="goal"', self.sade.get(self.here).html)

    def test_the_days_are_compared_with_the_confirmed_one(self):
        self.week()
        page = self.set(130, 80)
        self.assertIn("Above the target on 5 of 6 days", page.text)
        self.assertEqual(page.html.count('class="goal"'), 2)
        page = self.sade.get(self.at)
        self.assertIn("Blood pressure 129/78 Today. Dashed line: the target, 130/80", page.text)
        self.assertEqual([page.html.count(f'class="{c}"') for c in ("goal", "gap")], [1, 1])
        self.assertIn("The target is 130/80. Wednesday ", page.html)
        self.assertIn("Not above the target on any of 6 days", self.set(140, 90).text)

    def test_the_owner_s_page_has_no_chart_without_a_reading_lately(self):
        self.assertIn("Blood pressure No readings yet", self.sade.get(self.at).text)
        self.watch(138, 84, timedelta(days=9))
        page = self.sade.get(self.at)
        self.assertIn("Blood pressure 138/84. 29 November, 3 pm.", page.text)
        self.assertNotIn('class="tile"', page.html)

    def test_a_reading_at_the_target_isn_t_above_it(self):
        self.watch(130, 80)
        self.assertIn("Not above", self.set(130, 80).text)

    def test_who_set_it_is_on_record(self):
        self.set(130, 80), self.set(140, 90)
        self.assertEqual(self.record()[0], ("blood_pressure_target", {"target": "130/80"}, {"target": "140/90"}))
        self.assertIn("You changed Mum’s blood pressure target 140/90, was 130/80.", self.sade.get(f"{self.at}/changes").text)

    def test_one_that_can_t_be_right_is_refused(self):
        for upper, lower in ((80, 130), (130, 20), ("", 80), (999, 80)):
            self.assertEqual(self.set(upper, lower).status, 400)
        self.assertIsNone(self.coach.circle(self.circle).blood_pressure.target)

    def test_two_readings_a_day_count_as_their_average(self):
        self.watch(150, 90, timedelta(hours=2)), self.watch(130, 70, timedelta(hours=1))
        self.assertIn('aria-label="Tuesday 140 over 80"', self.sade.get(self.here).html)

    def test_the_owner_sees_the_chart_with_the_readings(self):
        self.week()
        self.assertIn('<svg viewBox="0 0 320', self.folake.get(f"{self.here}/readings").html)
        self.assertNotIn('<svg viewBox="0 0 320', self.sade.get(f"{self.here}/readings").html)


class VeryHighPageTests(Pressure):
    def test_whoever_types_one_in_reads_what_to_do(self):
        page = self.save(186, 112)
        self.assertIn("186/112 is a very high reading", page.text)
        self.assertIn("Is any of this happening to Mum now?", page.text)
        self.assertIn("call an ambulance now", page.text)
        self.assertNotIn("tel:", page.html)
        self.assertNotRegex(page.text, WORDS)
        self.assertIn("happening to you now", self.save(187, 112, self.folake).text)

    def test_the_line_is_above_180_or_above_120(self):
        for upper, lower, is_high in ((180, 120, False), (181, 80, True), (150, 121, True)):
            self.assertEqual(self.save(upper, lower).path.endswith("/very-high"), is_high, (upper, lower))

    def test_one_from_days_ago_says_nothing_about_now(self):
        self.assertTrue(self.save(190, 110, day="2026-12-06").path.endswith("/readings"))
        self.assertTrue(self.sade.get(f"{self.here}/very-high").path.endswith("/readings"))

    def test_the_owner_is_told_at_once_about_one_from_a_device_and_once(self):
        self.watch(186, 112, timedelta(minutes=5))
        self.coach.tick()
        sent = [n for n in self.ask(self.phone, "GET", "/notifications")[1]["notifications"] if "very high" in n["title"]]
        self.assertEqual([n["title"] for n in sent], ["186/112 is a very high reading"])
        self.assertIn("call an ambulance now", sent[0]["body"])
        self.assertNotRegex(sent[0]["body"], WORDS)
        [to_do] = [i for i in self.to_dos() if i.startswith("high-pressure")]
        self.assertEqual(self.ask(self.phone, "POST", f"/reminders/{to_do}/done", {})[0], 200)
        self.assertEqual(self.to_dos(), [])

    def test_what_to_do_leaves_home_after_a_day(self):
        self.watch(186, 112)
        self.s.clock.advance(hours=25)
        self.assertEqual(self.to_dos(), [])

    def test_old_readings_that_arrive_together_tell_nobody(self):
        self.watch(186, 112, timedelta(hours=25))
        self.assertEqual(self.to_dos(), [])


class AlertTests(Missed):
    """Sade and Tayo and Femi want to know; it is 15:00."""

    def setUp(self):
        super().setUp()
        self.sade.post(f"{self.at}/features", module="blood_pressure", on="1")
        self.here = f"{self.at}/blood-pressure"

    fields, type_in, save, watch, readings = Pressure.fields, Pressure.type_in, Pressure.save, Pressure.watch, Pressure.readings

    def on_page(self, who):
        return self.people[who].get(f"{self.at}/very-high").text

    def answer(self, who, said):
        page = self.people[who].get(f"{self.at}/very-high")
        form = page.find(rf'<form[^>]*>((?:<input[^>]*>)*<input type="hidden" name="answer" value="{said}">.*?)</form>')
        return self.people[who].post(f"{self.at}/very-high", **dict(re.findall(r'name="(\w+)" value="([^"]*)"', form)))

    def test_everyone_who_wants_to_know_is_told_as_soon_as_it_arrives(self):
        self.watch(186, 112)
        self.assertEqual(self.pushed(), ["femi", "sade", "tayo"])
        self.coach.tick()
        self.assertEqual(self.pushed(), [])

    def test_but_not_whoever_typed_it_in(self):
        page = self.save(186, 112)
        self.assertEqual(self.pushed(), ["femi", "tayo"])
        self.assertIn("The others who see Mum’s data and chose this alert have been told.", page.text)

    def test_the_owner_reads_who_was_told(self):
        self.assertRegex(self.save(186, 112, self.folake).text, r"have been alerted")

    def test_nor_someone_who_turned_it_off(self):
        self.tayo.post(f"{self.at}/alerts", asked="pressure", not_up="1")
        self.watch(186, 112)
        self.assertEqual(self.pushed(), ["femi", "sade"])
        self.assertNotIn("very high", self.tayo.get("/").text)

    def test_it_comes_through_quiet_hours_unless_they_said_not_to(self):
        for who in (self.sade, self.tayo):
            who.post("/preferences", voice="1", cadence="daily", quiet_start="14:00", quiet_end="16:00", zone="UTC")
        self.tayo.post(f"{self.at}/alerts", asked="pressure", high_pressure="1")
        self.watch(186, 112)
        self.assertEqual(self.pushed(), ["femi", "sade"])
        self.assertEqual(self.pushes(16, 10), [("16:00", ["tayo"])])

    def test_the_page_says_what_was_measured_and_what_to_do(self):
        self.watch(186, 112)
        text = self.on_page("sade")
        for said in ("Mum’s blood pressure was very high: 186/112", "Today, 3 pm.", "ambulance now", "No later reading yet.", "Nobody is checking yet."):
            self.assertIn(said, text)
        self.assertNotRegex(text, WORDS)
        self.s.clock.advance(minutes=10)
        self.watch(150, 90)
        self.assertIn("A later reading: 150/90. Today, 3:10 pm.", self.on_page("sade"))
        self.assertIn("Nobody is checking yet.", self.on_page("sade"))

    def test_someone_checks_and_the_others_hear_how_it_went(self):
        self.watch(186, 112)
        self.answer("sade", "check")
        self.assertIn("is checking, since 3 pm. You’ll be told how it went.", self.on_page("tayo"))
        self.answer("sade", "fine")
        self.assertIn("checked on Aunty about the very high blood pressure, and says they’re all right.", self.told("femi"))
        self.assertIn("No alerts about", self.on_page("tayo"))
        self.coach.tick()
        self.assertEqual(self.readings(), ["186/112"])
        self.assertIn("No alerts about", self.on_page("tayo"))

    def test_a_second_one_tells_them_again_unless_someone_is_checking(self):
        self.watch(186, 112)
        self.pushed()
        self.s.clock.advance(minutes=10)
        self.watch(190, 112)
        self.assertEqual(self.pushed(), ["femi", "sade", "tayo"])
        self.answer("sade", "check")
        self.s.clock.advance(minutes=10)
        self.watch(195, 112)
        self.assertEqual(self.pushed(), [])
        self.assertIn("195/112", self.on_page("sade"))

    def test_one_typed_wrong_and_removed_takes_the_alert_with_it(self):
        self.save(186, 112)
        self.sade.post(f"{self.here}/readings/1/remove")
        self.assertIn("No alerts about", self.on_page("tayo"))
        self.pushed()
        self.save(188, 112)
        self.assertEqual(self.pushed(), ["femi", "tayo"])

    def test_missed_doses_have_their_own_alert(self):
        self.miss_two()
        self.watch(186, 112)
        self.answer("sade", "fine")
        self.assertIn("hasn’t answered 2 reminders", self.told("sade"))

    def test_turned_off_there_is_none(self):
        self.watch(186, 112)
        self.sade.post(f"{self.at}/features", module="blood_pressure", on="0")
        self.assertIn("No alerts about", self.on_page("sade"))


class WhichAlertsTests(Pages):
    """Someone new is asked once, on their first visit after the owner let them in."""

    def setUp(self):
        super().setUp()
        with self.coach.store.transaction() as db:
            db.execute("UPDATE membership SET alerts_asked = 0 WHERE circle_id = ?", (self.circle,))

    def test_asked_once_and_everything_starts_ticked(self):
        self.confirm(self.say("stroke"), "blood_pressure")
        page = self.sade.get(self.at)
        self.assertIn("What should we alert you about?", page.text)
        self.assertEqual(self.ticked(page), {"high_pressure", "high_pressure_wakes", "not_up", "phone_offline", "phone_back"})
        page = self.sade.post(f"{self.at}/alerts", asked="pressure", high_pressure="1")
        self.assertEqual(page.path, self.at)
        me = self.coach.store.caregiver(self.circle, self.sade_id)
        self.assertEqual((me.high_pressure, me.high_pressure_wakes, me.not_up), (True, False, False))
        self.assertNotIn("What should we alert you about?", self.sade.get(self.at).text)
        self.assertIn(f"{self.at}/alerts", self.sade.get("/preferences").html)

    def test_blood_pressure_is_left_out_while_it_is_off_and_not_turned_off_by_that(self):
        page = self.sade.get(self.at)
        self.assertEqual(self.offered(page), {"not_up", "phone_offline", "phone_back"})
        self.assertNotIn("lood pressure", page.text)
        self.sade.post(f"{self.at}/alerts", asked="")
        self.assertTrue(self.coach.store.caregiver(self.circle, self.sade_id).high_pressure)

    def test_the_owner_isn_t_asked(self):
        self.assertNotIn("What should we alert you about?", self.folake.get(self.at).text)
        self.assertEqual(self.folake.get(f"{self.at}/alerts").status, 403)


if __name__ == "__main__":
    unittest.main()
