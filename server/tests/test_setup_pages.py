"""Conditions and measurements, the modules they suggest, and the page with the record of settings changes (#72)."""
import re
import unittest
from datetime import timedelta

from tests.harness import LINGO, Browser, Server, sample
from tests.test_admin_page import Admin
from tests.test_roles import NOW, Circle
from tests.test_web_sign_in import Web

SET_UP, SENSOR = "choose-features", "glucose-sensor"
BODY = {"sex": "female", "born": "1950", "height": "165", "weight": "70,4"}


class Pages(Circle):
    """Folake's new circle, nothing chosen yet: Sade is her primary caregiver, in a browser; Folake uses the app."""

    def setUp(self):
        super().setUp()
        self.circle = self.coach.new_circle("Folake", confirmed=False)
        self.owner = self.owner_of(self.circle)
        self.at = f"/people/{self.circle}"
        self.phone = self.token(self.owner)
        self.sade_id = self.caregiver(primary=True, owner_alias="Mum")
        self.sade = self.browser(self.sade_id)
        self.folake = self.app(self.phone)

    def browser(self, person):
        browser = Browser(self.s)
        browser.post("/in/" + self.coach.new_sign_in_link(person))
        return browser

    def app(self, token):
        """The pages as the app opens them."""
        browser = Browser(self.s)
        browser.cookies["coach_phone"] = token
        return browser

    def modules(self):
        return {m for m, on in self.ask(self.phone, "GET", "/settings/modules")[1].items() if on}

    def to_dos(self):
        self.coach.tick()
        return [r["id"] for r in self.ask(self.phone, "GET", "/reminders")[1]["reminders"]]

    def record(self):
        return [(c["setting"], c["old"], c["new"]) for c in self.ask(self.phone, "GET", "/settings/changes")[1]["changes"]]

    def say(self, *conditions):
        """Ticks these conditions; answers the list of features that follows."""
        page = self.sade.post(f"{self.at}/setup", **{c: "1" for c in conditions})
        self.assertEqual((page.status, page.path), (200, f"{self.at}/setup/measurements"))
        return self.sade.get(f"{self.at}/setup/features")

    def confirm(self, page, *modules):
        return self.sade.post(f"{self.at}/setup/features", **{f: page.find(f'name="{f}" value="([^"]*)"') for f in ("listed", "because")},
                              **{m: "1" for m in modules})

    def ticked(self, page):
        return set(re.findall(r'type="checkbox" name="([^"]+)" value="1" checked', page.html))

    def offered(self, page):
        return set(re.findall(r'type="checkbox" name="([^"]+)"', page.html))

    def sensor(self, ago=timedelta(hours=1), key="g"):
        status, body = self.ask(self.phone, "POST", "/samples", {"samples": [
            sample("blood_glucose", key, self.s.clock.now - ago, source=LINGO, mg_dl=100)]})
        self.assertEqual(status, 200, body)


class SuggestionTests(Pages):
    def test_a_new_circle_has_everything_off_until_someone_confirms(self):
        self.assertEqual(self.modules(), set())
        self.assertEqual(self.to_dos(), [SET_UP])
        page = self.say("prediabetes")
        self.assertEqual(self.modules(), set())
        self.confirm(page, "meals")
        self.assertEqual(self.modules(), {"meals"})
        self.assertEqual(self.to_dos(), [])

    def test_leaving_them_all_off_is_an_answer_too(self):
        self.to_dos()
        self.confirm(self.say())
        self.assertEqual((self.modules(), self.to_dos(), self.record()), (set(), [], []))

    def test_each_condition_ticks_the_modules_it_suggests(self):
        for condition, suggested in {
            "stroke": {"weigh_in", "medication", "blood_pressure"}, "high_blood_pressure": {"medication", "blood_pressure"}, "afib": {"medication"},
            "diabetes": {"meals", "weigh_in", "medication"},
            "prediabetes": {"meals", "weigh_in"}, "sleep_apnea": {"sleep"}, "weight_goal": {"meals", "weigh_in"},
        }.items():
            with self.subTest(condition):
                page = self.say(condition)
                self.assertEqual(self.ticked(page), suggested)
                self.assertEqual(self.offered(page), {"meals", "weigh_in", "walk", "sleep", "medication", "blood_pressure"})
        self.assertIn("Suggested: stroke and diabetes", self.say("stroke", "diabetes").text)

    def test_one_turned_down_comes_back_only_for_a_new_reason(self):
        self.confirm(self.say("diabetes"), "meals")
        self.assertEqual(self.ticked(self.say("diabetes")), {"meals"})
        self.assertEqual(self.ticked(self.say("diabetes", "sleep_apnea")), {"meals", "sleep"})
        self.assertEqual(self.ticked(self.say("diabetes", "stroke")), {"meals", "weigh_in", "medication", "blood_pressure"})

    def test_turning_one_off_on_the_features_page_turns_the_suggestion_down(self):
        self.confirm(self.say("diabetes"), "meals", "weigh_in")
        page = self.sade.post(f"{self.at}/features", module="meals", on="0")
        self.assertIn("Meals and calorie budget Off. Tap to turn on", page.text)
        self.assertEqual(self.ticked(self.say("diabetes")), {"weigh_in"})

    def test_a_condition_taken_back_leaves_nothing_behind(self):
        self.confirm(self.say("diabetes"))
        self.confirm(self.say())
        self.assertNotIn("diabetes", repr(self.dump()))

    def test_unknown_conditions_and_features_are_refused(self):
        before = self.dump()
        self.assertEqual(self.sade.post(f"{self.at}/setup", gout="1").status, 400)
        self.assertEqual(self.sade.post(f"{self.at}/setup/features", listed="meals,nothing", because="").status, 400)
        self.assertEqual(self.sade.post(f"{self.at}/setup/features", listed="meals", because="", walk="1").status, 400)
        self.assertEqual(self.sade.post(f"{self.at}/features", module="nothing", on="1").status, 400)
        without_visits = lambda dump: [line for line in dump if "web_session" not in line]
        self.assertEqual(without_visits(self.dump()), without_visits(before))


class SensorTests(Pages):
    def setUp(self):
        super().setUp()
        self.confirm(self.say())

    def test_glucose_isnt_mentioned_until_a_sensor_has_sent_data(self):
        self.assertNotIn("lucose", self.sade.get(f"{self.at}/features").text)
        self.assertNotIn("glucose", self.offered(self.say()))

    def test_a_sensor_asks_and_turns_nothing_on_by_itself(self):
        self.sensor()
        self.assertEqual((self.modules(), self.to_dos()), (set(), [SENSOR]))
        self.assertIn("Mum’s glucose sensor is sending data", self.sade.get(f"{self.at}/features").text)
        self.assertIn("Your glucose sensor is sending data", self.folake.get("/people/mine/features").text)
        page = self.sade.post(f"{self.at}/device", on="1")
        self.assertIn("Glucose On. Tap to turn off", page.text)
        self.assertEqual((self.modules(), self.to_dos()), ({"glucose"}, []))

    def test_not_now_isnt_asked_again(self):
        self.sensor()
        self.to_dos()
        page = self.sade.post(f"{self.at}/device", on="0")
        self.assertIn("Glucose Off. Tap to turn on", page.text)
        self.sensor(key="g2")
        self.assertEqual((self.modules(), self.to_dos(), self.record()), (set(), [], []))
        self.assertEqual(self.ticked(self.say()), set())

    def test_a_sensor_quiet_for_30_days_is_no_longer_theirs(self):
        self.sensor(ago=timedelta(days=31))
        self.assertEqual(self.to_dos(), [])
        self.assertNotIn("lucose", self.sade.get(f"{self.at}/features").text)
        self.assertIsNone(self.ask(self.phone, "GET", "/today")[1]["glucose"])

    def test_a_sensor_that_comes_back_unanswered_asks_again(self):
        self.sensor()
        self.assertEqual(self.to_dos(), [SENSOR])
        self.s.clock.advance(days=31)
        self.assertEqual(self.to_dos(), [])
        self.sensor(key="back")
        self.assertEqual(self.to_dos(), [SENSOR])

    def test_only_who_can_change_it_is_asked(self):
        self.sensor()
        self.assertIn("Mum’s glucose sensor is sending data", self.sade.get(self.at).text)
        self.assertNotIn("lucose", self.browser(self.caregiver()).get(self.at).text)


class NewSensorTests(Pages):
    def test_a_sensor_seen_before_the_first_setup_is_part_of_it(self):
        self.sensor()
        self.assertEqual(self.to_dos(), [SET_UP])
        page = self.say()
        self.assertEqual(self.ticked(page), {"glucose"})
        self.confirm(page)
        self.assertEqual((self.modules(), self.to_dos()), (set(), []))

    def test_what_changed_while_the_list_was_open_isnt_turned_down_unseen(self):
        for change, ticked in ((self.sensor, {"glucose"}), (lambda: self.say("prediabetes"), {"glucose", "meals", "weigh_in"})):
            page = self.sade.get(f"{self.at}/setup/features")
            change()
            again = self.confirm(page, "walk")
            self.assertEqual((again.path, self.ticked(again)), (f"{self.at}/setup/features", ticked))
            self.assertEqual((self.modules(), self.to_dos()), (set(), [SET_UP]))


class MeasurementTests(Pages):
    def save(self, **fields):
        return self.sade.post(f"{self.at}/setup/measurements", **{**BODY, **fields})

    def test_they_are_saved_and_shown_again(self):
        self.assertEqual(self.save().path, f"{self.at}/setup/features")
        self.assertEqual(self.ask(self.phone, "GET", "/profile")[1], {"sex": "female", "age": 76, "height_cm": 165, "weight_kg": 70.4})
        page = self.sade.get(f"{self.at}/setup/measurements")
        self.assertEqual([page.find(f'name="{f}" value="([^"]*)"') for f in ("born", "height", "weight")], ["1950", "165", "70.4"])

    def test_saving_what_is_shown_changes_nothing(self):
        # As the app stores feet, inches and pounds.
        self.ask(self.phone, "PUT", "/profile", {"sex": "female", "birth_year": 1950, "height_cm": 170.18, "weight_kg": 70.306817})
        before = self.record()
        self.save(height="170.2", weight="70.3")
        self.assertEqual(self.record(), before)
        self.assertEqual(self.ask(self.phone, "GET", "/profile")[1]["height_cm"], 170.18)

    def test_wrong_ones_are_refused_with_what_was_typed_kept(self):
        for fields, said in (({"height": "16"}, "Height in cm must be"), ({"weight": "heavy"}, "Weight in kg must be"),
                             ({"born": "1850"}, "Year of birth must be"), ({"sex": ""}, "Choose a sex")):
            with self.subTest(fields):
                page = self.save(**fields)
                self.assertEqual(page.status, 400)
                self.assertIn(said, page.text)
                self.assertIn(f'value="{fields.get("height", "165")}"', page.html)
        self.assertIsNone(self.ask(self.phone, "GET", "/profile")[1]["sex"])
        self.assertEqual(self.record(), [])


class RecordTests(Pages):
    def test_conditions_and_measurements_say_only_that_they_changed(self):
        for _ in range(2):
            self.say("sleep_apnea", "afib")
            self.sade.post(f"{self.at}/setup/measurements", **BODY)
        self.assertEqual(self.record(), [("profile", None, None), ("conditions", None, None)])
        stored = repr([line for line in self.dump() if "settings_change" in line and "INSERT" in line])
        for value in ("apnea", "afib", "1950", "165", "70.4", "female"):
            self.assertNotIn(value, stored)
        page = self.browser(self.caregiver()).get(f"{self.at}/changes").text
        self.assertIn("zz-alias changed Folake’s conditions", page)
        self.assertIn("zz-alias changed Folake’s measurements", page)
        for value in ("apnea", "AFib", "1950", "165", "70.4", "emale"):
            self.assertNotIn(value, page)

    def test_a_refused_change_adds_none(self):
        self.sade.post(f"{self.at}/setup", gout="1")
        self.browser(self.caregiver()).post(f"{self.at}/setup", stroke="1")
        self.assertEqual(self.record(), [])

    def test_everyone_reads_it_in_their_own_words(self):
        self.ask(self.phone, "POST", "/samples", {"zone": "Africa/Lagos", "samples": []})
        self.ask(self.phone, "PUT", "/settings/sleep", {"bedtime": "23:00", "wake": "07:00"})
        self.s.clock.advance(days=1)
        self.ask(self.token(self.sade_id), "PUT", "/settings/sleep", {"bedtime": "22:00", "wake": "07:00"})
        self.confirm(self.say(), "walk", "sleep")
        self.coach.circle(self.circle).change_setting("modules", {"walk": False}, self.owner_of())
        self.ask(self.phone, "PUT", "/settings/walk-times", {"times": ["12:30"]})
        self.ask(self.phone, "PUT", "/settings/budget", {"deficit": 300})
        self.ask(self.phone, "PUT", "/settings/meal-windows", {"windows": [{"name": "lunch", "start": "12:00", "end": "14:00"}]})
        theirs = self.sade.get(f"{self.at}/changes").text
        for line in ("Mum changed their meal times lunch 12 pm to 2 pm, was not set. Today, 4 pm",
                     "Mum changed their calorie budget Calories under the burn 300, was 500. Today",
                     "Mum changed their walk times 12:30 pm, was not set. Today",
                     "The person who set the app up turned off Walk reminder It was on. Today, 4 pm",
                     "You turned on Walk reminder and Wind-down and morning summary They were off. Today, 4 pm",
                     "You changed Mum’s bedtime 10 pm, was 11 pm. Today, 4 pm",
                     "Mum changed their sleep times Bedtime 11 pm, was not set. Wake time 7 am, was not set. Yesterday, 4 pm",
                     "Times are where Mum is"):
            self.assertIn(line, theirs)
        own = self.folake.get("/people/mine/changes").text
        self.assertIn("You changed your meal times", own)
        self.assertIn("zz-alias changed your bedtime", own)
        self.assertNotIn("Times are where", own)

    def test_with_nothing_changed_it_says_so(self):
        self.assertIn("Nothing yet", self.sade.get(f"{self.at}/changes").text)


class WhoTests(Pages):
    PAGES = ("/features", "/setup", "/setup/measurements", "/setup/features")

    def test_who_only_sees_gets_the_record_but_none_of_the_settings(self):
        viewer = self.browser(self.caregiver())
        page = viewer.get(self.at)
        self.assertIn("What was changed", page.text)
        self.assertNotIn("Features", page.text)
        self.assertEqual(viewer.get(f"{self.at}/changes").status, 200)
        for path in self.PAGES:
            self.assertEqual((viewer.get(self.at + path).status, viewer.post(self.at + path).status), (403, 403), path)

    def test_nobody_else_gets_in(self):
        self.say("stroke")
        outsider = self.owner_of(self.coach.new_circle("Bola"))
        for who, browser, status in (("nobody", Browser(self.s), 401), ("another owner", self.browser(outsider), 404),
                                     ("the admin", self.browser(self.owner_of()), 404),
                                     ("a caregiver not allowed yet", self.browser(self.caregiver(allowed=False, primary=True)), 404)):
            for path in ("", "/changes", *self.PAGES):
                with self.subTest(who, path=path):
                    page = browser.get(self.at + path)
                    self.assertEqual(page.status, status)
                    self.assertNotIn("Folake", page.text)

    def test_nothing_is_entered_before_the_owner_agrees(self):
        self.s.agreed = False
        circle = self.coach.store.add_circle(NOW, "Rose")
        self.coach.add_caregiver(circle, self.sade_id, "S", primary=True)
        self.coach.allow_caregiver(circle, self.sade_id)
        page = self.sade.post(f"/people/{circle}/setup", stroke="1")
        self.assertEqual(page.status, 428)
        self.assertIn("Rose hasn’t agreed yet", page.text)
        self.assertNotIn("circle_condition\" VALUES", repr(self.dump()))

    def test_your_people_leads_there(self):
        self.assertEqual(self.sade.get("/").find(r'href="(/people/[0-9]+)"'), self.at)
        self.assertIn(f'href="{self.at}/features"', self.sade.get(self.at).html)


class AppTests(Pages):
    def test_the_app_is_signed_in_to_its_owners_pages_by_its_own_token(self):
        page = self.folake.get("/people/mine/features")
        self.assertIn("Your features", page.text)
        # Where the app takes over again.
        self.assertEqual(page.find(r'class="back" href="([^"]*)"'), "/")
        self.assertIn("You’ve had a stroke", self.folake.get("/people/mine/setup").text)
        self.assertIn("Has had a stroke", self.sade.get(f"{self.at}/setup").text)
        self.assertNotIn("Set-Cookie", page.headers)

    def test_an_unpaired_phone_and_a_read_only_token_get_nothing(self):
        self.token(self.owner)
        self.assertEqual(self.folake.get("/people/mine/features").status, 401)
        reader = self.token(self.owner_of(), read_only=True)
        self.assertEqual(self.app(reader).get("/people/mine/features").status, 401)

    def test_a_phone_doesnt_open_the_admin_page(self):
        self.assertEqual(self.app(self.token(self.owner_of())).get("/admin").status, 401)

    def test_another_sites_form_is_refused(self):
        page = self.folake.post("/people/mine/setup", {"Origin": "https://evil.example"}, stroke="1")
        self.assertEqual(page.status, 403)
        self.assertEqual(self.record(), [])


class AdminTests(Admin):
    def test_an_admin_switches_modules_without_seeing_why(self):
        coach = self.coach.circle(self.circle)
        coach.change_setting("conditions", {"conditions": ["stroke", "diabetes"]}, coach.data.owner_id)
        coach.change_setting("profile", {"sex": "female", "birth_year": 1950, "height_cm": 165, "weight_kg": 70.4}, coach.data.owner_id)
        page = self.page.post(f"{self.here}/features", module="weigh_in", on="0")
        self.assertIn("Weigh-in Off", page.text)
        for path in (self.here, f"{self.here}/features", "/admin"):
            text = self.page.get(path).text
            for word in ("stroke", "iabetes", "Suggested", "1950", "165", "70.4"):
                self.assertNotIn(word, text)
        self.assertEqual(self.page.get(f"/people/{self.circle}/setup").status, 404)


class PeopleTests(Web):
    def test_a_first_circle_in_a_new_database_starts_off_too(self):
        with Server(rules=[], confirmed=False, upgraded=False) as s:
            self.assertEqual(set(s.call("GET", "/settings/modules", token=s.pair())[1].values()), {False})


if __name__ == "__main__":
    unittest.main()
