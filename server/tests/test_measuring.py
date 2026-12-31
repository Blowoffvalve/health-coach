"""Reminders to measure blood pressure, and to set the watch up with a cuff again (#157): what the phone is told to show, what counts
towards the daily cap, what ends a reminder, and who sees what."""
import unittest
from datetime import timedelta

from coach import engine
from tests.harness import Stream, sample
from tests.test_blood_pressure import SAMSUNG, Pressure
from tests.test_notifications import Rules, prompt

DAYS = {f"day{d}": "1" for d in range(1, 8)}
TITLE = "Measure your blood pressure"


class Measuring(Pressure):
    """As `Pressure`: Tuesday 8 December 2026, 15:00 where Folake is (UTC)."""

    def setUp(self):
        super().setUp()
        self.coach.rules.append(engine.measure)
        self.coach.tick()

    def remind(self, first="09:00", second="", who=None, **more):
        page = (who or self.sade).post(f"{self.here}/reminders", **{"on": "1", "time": first, "second": second, **DAYS, **more})
        self.assertEqual(page.status, 200, page.text)
        return page

    shows = ["device"]  # what the app says it can show; an older one says nothing

    def sync(self, *skipped):
        status, body = self.s.call("POST", "/medicines/sync", {"shows": self.shows, "skipped": [{"reminder": i, "skipped": on} for i, on in skipped]}, token=self.phone)
        self.assertEqual(status, 200, body)
        return body["measuring"]

    def shown(self):
        """What the phone shows: (title, state, step, whether it makes a sound)."""
        return [(r["title"], r["state"], r["step"], r["sound"] is not None) for r in self.sync()["reminders"]]

    def until(self, hour, minute=0, days=0):
        """Moves the clock there with the scheduler running, every 10 minutes, or every hour of the night. Answers the messages about measuring, as (when, title)."""
        to, sent = self.s.clock.now.replace(hour=hour, minute=minute) + timedelta(days=days), []
        while self.s.clock.now < to:
            now = self.s.clock.now
            every = 60 if now.hour < 8 else 10
            self.s.clock.now = min(to, now + timedelta(minutes=every - now.minute % every))
            sent += [(f"{self.s.clock.now:%d %H:%M}", n["title"]) for n in self.coach.tick() if n["kind"] == "measure"]
        return sent


class ReminderTests(Measuring):
    def test_nobody_is_reminded_until_someone_turns_it_on(self):
        self.assertEqual(self.until(23, days=1), [])
        self.assertEqual(self.sync(), {"on": False, "reminders": []})
        self.assertIn("Reminders to measure Off", self.sade.get(f"{self.here}/readings").text)

    def test_home_screen_then_lock_screen_then_one_sound_in_the_evening(self):
        self.remind()
        self.assertEqual(self.until(8, 55, days=1), [])
        self.assertEqual(self.shown(), [])
        self.until(9)
        self.assertEqual(self.shown(), [(TITLE, "open", 1, False)])
        self.assertEqual(self.until(9, 10), [("09 09:10", TITLE)])
        self.assertEqual(self.shown(), [(TITLE, "open", 2, False)])
        self.assertEqual(self.until(18, 55), [])
        self.assertEqual(self.until(19), [("09 19:00", TITLE)])
        self.assertEqual(self.shown(), [(TITLE, "open", 3, True)])
        self.assertEqual(self.until(23, 55), [])
        # The next day starts again.
        self.until(0, 5, days=1)
        self.assertEqual(self.shown(), [])

    def test_a_sound_the_phone_hears_of_late_isn_t_made(self):
        self.remind()
        self.until(20, 30, days=1)
        self.assertEqual(self.shown(), [(TITLE, "open", 3, False)])

    def test_never_more_than_one_sound_a_day(self):
        self.remind("09:00", "20:00")
        sent = self.until(23, 55, days=1)
        self.assertEqual([at for at, _ in sent], ["08 20:10", "08 20:30", "09 09:10", "09 19:00", "09 20:10"])

    def test_a_time_in_the_evening_has_its_quiet_steps_first(self):
        self.remind("19:30")
        self.assertEqual([at for at, _ in self.until(23)], ["08 19:40", "08 20:00"])

    def test_no_sound_in_quiet_hours(self):
        self.folake.post("/people/mine/preferences", voice="1", quiet_start="18:00", quiet_end="08:00")
        self.remind()
        self.assertEqual([at for at, _ in self.until(23, 55, days=1)], ["09 09:10"])

    def test_a_sound_due_just_before_quiet_hours_isn_t_made_in_them(self):
        self.folake.post("/people/mine/preferences", voice="1", quiet_start="19:20", quiet_end="08:00")
        self.remind()
        self.until(19, days=1)
        self.assertTrue(self.sync()["reminders"][0]["sound"])
        self.until(19, 20)
        self.assertIsNone(self.sync()["reminders"][0]["sound"])

    def test_nothing_is_sent_while_they_sleep_and_it_isn_t_lost(self):
        self.s.call("PUT", "/settings/sleep", {"bedtime": "22:00", "wake": "10:00"}, token=self.phone)
        self.remind()
        self.assertEqual([at for at, _ in self.until(12, days=1)], ["09 10:00"])

    def test_only_on_the_days_chosen(self):
        page = self.sade.post(f"{self.here}/reminders", on="1", time="09:00", second="", day4="1")
        self.assertIn("Thursday at 9 am", page.text)
        self.assertEqual([at for at, _ in self.until(23, days=3)], ["10 09:10", "10 19:00"])

    def test_turned_on_after_todays_time_it_starts_tomorrow(self):
        self.remind("09:00")
        self.until(15, 30)
        self.assertEqual(self.shown(), [])

    def test_adding_a_time_leaves_the_one_being_asked_about(self):
        self.remind()
        self.until(10, days=1)
        self.remind("09:00", "20:00")
        self.assertEqual(self.shown(), [(TITLE, "open", 2, False)])
        self.assertEqual([at for at, _ in self.until(23)], ["09 19:00", "09 20:10"])

    def test_a_new_time_that_has_passed_isn_t_asked_about_today(self):
        self.remind()
        self.until(12, days=1)
        self.remind("11:00")
        self.assertEqual(self.shown(), [])

    def test_turned_off_it_is_gone_at_once(self):
        self.remind()
        self.until(10, days=1)
        self.sade.post(f"{self.here}/reminders", time="09:00", second="", **DAYS)
        self.assertEqual(self.sync(), {"on": False, "reminders": []})

    def test_with_the_module_off_nothing_shows(self):
        self.remind()
        self.sade.post(f"{self.at}/features", module="blood_pressure", on="0")
        self.assertEqual(self.until(23, days=1), [])
        self.assertEqual(self.sync(), {"on": False, "reminders": []})

    def test_the_phone_shows_it_itself_so_the_stream_only_says_to_ask(self):
        self.remind()
        self.until(9, 5, days=1)
        with Stream(self.s, self.phone) as stream:
            self.until(9, 10)
            version = self.coach.circle(self.circle).medication.version
            self.assertEqual(self.coach.circle(self.circle)._sent("expires_utc <= created_utc", "kind = 'measure'"), [(1,)])
            self.assertEqual(stream.status, 200)
        self.until(19)
        self.assertGreater(self.coach.circle(self.circle).medication.version, version)


class CapTests(Measuring):
    def fill(self, places):
        rules = Rules()
        rules.proposals = [prompt("meal_prompt", f"m{n}") for n in range(places)]
        self.coach.rules.append(rules)
        with self.coach.store.transaction() as db:
            db.execute("UPDATE circle_module SET is_on = 1 WHERE circle_id = ?", (self.circle,))
            db.execute("INSERT OR IGNORE INTO circle_module (circle_id, module, is_on) VALUES (?, 'meals', 1)", (self.circle,))
        self.coach.tick()

    def capped(self):
        [(n,)] = self.coach.circle(self.circle)._sent("COUNT(*)", "local_date = '2026-12-08'")
        return n

    def test_with_no_place_left_it_stays_on_the_home_screen(self):
        self.fill(10)
        self.remind("16:00")
        self.assertEqual(self.until(23, 55), [])
        self.assertEqual(self.shown(), [(TITLE, "open", 1, False)])
        self.assertEqual(self.capped(), 10)

    def test_each_message_takes_a_place(self):
        self.fill(9)
        self.remind("16:00")
        self.assertEqual([at for at, _ in self.until(23, 55)], ["08 16:10"])
        self.assertEqual(self.capped(), 10)


class DoneTests(Measuring):
    def setUp(self):
        super().setUp()
        self.remind()
        self.until(9, 15, days=1)

    def test_a_reading_from_the_watch_ends_it(self):
        self.watch(138, 84)
        self.assertEqual(self.shown(), [("Blood pressure measured", "done", 2, False)])
        self.assertEqual(self.sync()["reminders"][0]["detail"], "Next: tomorrow, 9 am")
        self.assertEqual(self.until(23), [])
        self.assertEqual(self.shown(), [])

    def test_so_does_one_typed_in_by_anyone_and_removing_it_asks_again(self):
        version = self.coach.circle(self.circle).medication.version
        self.save(138, 84)
        self.assertEqual(self.shown()[0][1], "done")
        self.assertGreater(self.coach.circle(self.circle).medication.version, version)
        self.sade.post(f"{self.here}/readings/1/remove")
        self.assertEqual(self.shown()[0][1], "open")

    def test_one_from_just_before_counts_but_not_from_last_night(self):
        self.watch(138, 84, timedelta(hours=10))
        self.assertEqual(self.shown()[0][1], "open")
        self.watch(138, 84, timedelta(minutes=40))
        self.assertEqual(self.shown()[0][1], "done")

    def test_the_second_time_asks_again(self):
        self.remind("09:00", "17:00")
        self.until(10)
        self.save(138, 84)
        self.until(17)
        self.assertEqual(self.shown(), [(TITLE, "open", 1, False)])

    def test_a_skip_of_something_else_is_let_go(self):
        self.sync(("pressure-2026-12-01T09:00", True), ("cuff-2026-12-09", True), ("x", True))
        self.assertEqual(self.shown()[0][1], "open")

    def test_a_bad_skip_is_refused(self):
        for bad in ([{"reminder": 1, "skipped": True}], [{"reminder": "x"}], "x"):
            self.assertEqual(self.s.call("POST", "/medicines/sync", {"skipped": bad}, token=self.phone)[0], 400, bad)

    def test_someone_with_only_a_cuff_gets_a_button_to_say_it_or_without_a_yes_to_voice_to_type_it_in(self):
        [there] = self.sync()["reminders"]
        self.assertEqual((there["button"], there["page"]), ("Say the reading", "/people/mine/blood-pressure/readings/say"))
        self.s.agree(self.circle, ai_speech=False)
        [there] = self.sync()["reminders"]
        self.assertEqual((there["detail"], there["button"], there["page"]),
                         ("Sit still for 5 minutes, then use your cuff.", "Type in the reading", "/people/mine/blood-pressure/readings/add"))


class Asked(Measuring):
    """Wednesday 9 December, 9:15: asked to measure at 9."""

    def setUp(self):
        super().setUp()
        self.remind()
        self.until(9, 15, days=1)

    def there(self):
        [there] = self.sync()["reminders"]
        return there

    def tap(self, skipped=True):
        self.sync((self.there()["id"], skipped))

    def quiet(self, start, end):
        self.folake.post("/people/mine/preferences", voice="1", quiet_start=start, quiet_end=end)

    def places(self):
        [(n,)] = self.coach.circle(self.circle)._sent("COUNT(*)", "kind = 'measure' AND local_date = '2026-12-09'")
        return n


class PutOffTests(Asked):
    def test_later_comes_back_in_the_evening_with_the_one_sound(self):
        there = self.there()
        self.assertEqual(there["later"], "Remind me later")
        self.assertEqual(there["if_tapped"], {"title": "We'll remind you this evening", "detail": "If a reading arrives before then, we won't."})
        self.tap()
        off = self.there()
        self.assertEqual((off["state"], off["title"], off["detail"], off["button"]),
                         ("skipped", "We'll remind you this evening", "If a reading arrives before then, we won't.", None))
        self.assertEqual(off["if_tapped"], {"title": there["title"], "detail": there["detail"]})
        self.assertEqual(self.until(10, 20), [])
        self.assertEqual(self.shown(), [])
        self.assertEqual(self.until(18, 55), [])
        self.assertEqual(self.shown(), [])
        self.assertEqual(self.until(19), [("09 19:00", TITLE)])
        self.assertEqual(self.shown(), [(TITLE, "open", 3, True)])
        self.assertEqual(self.there()["later"], "Remind me tomorrow")
        self.assertEqual(self.until(23, 55), [])
        self.assertEqual(self.places(), 2)

    def test_undo(self):
        self.tap()
        self.tap(False)
        self.assertEqual((self.there()["state"], self.there()["later"]), ("open", "Remind me later"))

    def test_a_restart_of_the_server_keeps_the_promise(self):
        self.tap()
        self.coach._circles.clear()
        self.assertEqual([at for at, _ in self.until(23)], ["09 19:00"])

    def test_put_off_before_its_notification_it_uses_one_place(self):
        self.until(9, 0, days=1)
        self.tap()
        self.assertEqual([at for at, _ in self.until(23)], ["10 19:00"])

    def test_a_reading_before_the_evening_ends_it(self):
        self.tap()
        self.until(15)
        self.save(138, 84)
        self.assertEqual(self.shown()[0][1], "done")
        self.assertEqual(self.until(23), [])
        self.assertEqual(self.shown(), [])

    def test_the_second_time_waits_for_the_evening_too(self):
        self.remind("09:00", "17:00")
        self.tap()
        self.assertEqual(self.until(18, 55), [])
        self.assertEqual(self.shown(), [])
        self.assertEqual(self.until(19), [("09 19:00", TITLE)])

    def test_but_it_asks_as_usual_once_the_first_was_measured(self):
        self.remind("09:00", "17:00")
        self.tap()
        self.until(10)
        self.save(138, 84)
        self.assertEqual([at for at, _ in self.until(23)], ["09 17:10", "09 19:00"])

    def test_an_answer_that_arrives_after_the_reading_doesn_t_put_off_the_second_time(self):
        self.remind("09:00", "17:00")
        morning = self.there()["id"]
        self.until(10)
        self.save(138, 84)
        self.until(17, 15)
        self.sync((morning, True))
        self.assertEqual(self.there()["state"], "open")

    def test_in_the_evening_it_is_put_off_until_tomorrow(self):
        self.tap()
        self.until(19, 10)
        self.tap()
        off = self.there()
        self.assertEqual((off["state"], off["title"], off["detail"]), ("skipped", "We'll remind you tomorrow", "At 9 am"))
        self.tap(False)
        self.assertEqual(self.there()["state"], "open")
        self.tap()
        self.assertEqual([at for at, _ in self.until(12, days=1)], ["10 09:10"])
        self.assertEqual(self.there()["later"], "Remind me later")

    def test_put_off_in_the_evening_leaves_out_a_later_second_time(self):
        self.remind("09:00", "20:00")
        self.until(19, 10)
        self.tap()
        self.assertEqual(self.until(23), [])

    def test_next_time_if_it_isn_t_tomorrow_and_then_it_names_the_day(self):
        self.sade.post(f"{self.here}/reminders", on="1", time="09:00", second="", day3="1", day5="1")
        self.assertEqual(self.there()["later"], "Remind me later")
        self.until(19)
        self.assertEqual((self.there()["later"], self.there()["if_tapped"]), ("Remind me next time", {"title": "We'll remind you on Friday", "detail": "At 9 am"}))

    def test_when_the_evening_is_quiet_it_is_tomorrow_from_the_start(self):
        self.quiet("18:00", "08:00")
        self.assertEqual((self.there()["later"], self.there()["until"]), ("Remind me tomorrow", "2026-12-10T00:00:00.000Z"))
        morning = self.there()["id"]
        self.until(19, 30)
        # Tapped in the morning, without a connection.
        self.sync((morning, True))
        self.assertEqual(self.there()["title"], "We'll remind you tomorrow")
        self.assertEqual(self.until(23), [])

    def test_quiet_hours_set_after_it_was_put_off_are_kept(self):
        self.tap()
        self.quiet("18:00", "08:00")
        self.assertEqual(self.until(23), [])
        self.assertEqual(self.shown(), [])

    def test_a_morning_answer_that_arrives_in_the_evening_doesn_t_put_off_tomorrow(self):
        morning = self.there()["id"]
        self.until(19, 10)
        self.sync((morning, True))
        self.assertEqual(self.there()["state"], "open")

    def test_without_a_connection_the_mornings_goes_when_it_would_promise_an_evening_that_is_there(self):
        self.assertEqual(self.there()["until"], "2026-12-09T19:00:00.000Z")
        self.until(19)
        self.assertEqual(self.there()["until"], "2026-12-10T00:00:00.000Z")


class OlderAppTests(Asked):
    """Its button always says "Not today"."""
    shows = []

    def test_not_today_ends_the_day(self):
        self.assertEqual(self.there()["until"], "2026-12-10T00:00:00.000Z")
        self.tap()
        self.assertEqual((self.there()["state"], self.there()["title"]), ("skipped", "We'll remind you tomorrow"))
        self.assertEqual(self.until(23), [])
        self.assertEqual(self.shown(), [])
        self.assertEqual([at for at, _ in self.until(12, days=1)], ["10 09:10"])

    def test_also_when_it_arrives_in_the_evening_and_after_an_update_of_the_app(self):
        morning = self.there()["id"]
        self.until(19, 10)
        self.assertEqual(self.there()["id"], morning)
        self.sync((morning, True))
        self.shows = ["device"]
        self.assertEqual(self.there()["title"], "We'll remind you tomorrow")
        self.assertEqual(self.until(23), [])

    def test_it_can_be_undone(self):
        self.tap()
        self.tap(False)
        self.assertEqual(self.there()["state"], "open")


class SettingTests(Measuring):
    def test_the_page_says_what_is_set_and_the_change_is_recorded(self):
        page = self.sade.get(f"{self.here}/reminders")
        self.assertIn("Remind Mum to measure blood pressure", page.text)
        self.assertIn("It never speaks", page.text)
        self.assertNotIn("on", self.ticked(page))
        self.assertIn("Reminders to measure Every day at 9 am and 7 pm", self.remind("19:00", "09:00").text)
        self.assertIn("on", self.ticked(self.folake.get(f"{self.here}/reminders")))
        text = self.folake.get(f"{self.at}/changes").text
        self.assertIn("reminders to measure blood pressure", text)
        self.assertIn("Reminders on, was off.", text)

    def test_what_can_t_be_right_is_sent_back_and_changes_nothing(self):
        for sent, said in (({"time": "", "second": ""}, "Pick a time"), ({"time": "25:00"}, "Pick a time"), ({"second": "x"}, "Pick a time"),
                           ({"time": "09:00", "second": "10:30"}, "at least 2 hours")):
            with self.subTest(sent):
                page = self.sade.post(f"{self.here}/reminders", **{"on": "1", "time": "09:00", "second": "", **DAYS, **sent})
                self.assertEqual(page.status, 400)
                self.assertIn(said, page.text)
        page = self.sade.post(f"{self.here}/reminders", on="1", time="09:00", second="")
        self.assertEqual((page.status, "at least one day" in page.text), (400, True))
        self.assertIn("Reminders to measure Off", self.sade.get(f"{self.here}/readings").text)

    def test_only_the_owner_and_primary_caregivers(self):
        self.assertEqual(self.tayo.get(f"{self.here}/reminders").status, 403)
        self.assertEqual(self.tayo.post(f"{self.here}/reminders", on="1", time="09:00", **DAYS).status, 403)
        self.assertNotIn(f"{self.here}/reminders", self.tayo.get(f"{self.here}/readings").html)
        self.remind(who=self.folake)


class Watch(Measuring):
    """Folake's Galaxy Watch measures blood pressure: it also sends her heart rate."""

    def wear(self, ago=timedelta(), device="watch"):
        at = self.s.clock.now - ago
        status, body = self.ask(self.phone, "POST", "/samples", {"zone": "UTC", "samples": [
            sample("heart_rate", f"h{at}", at, at + timedelta(minutes=1), source=SAMSUNG, offset=0, series=[{"time": at.isoformat(), "bpm": 70}])
            | {"device_type": device}]})
        self.assertEqual(status, 200, body)

    def later(self, days, hour=12):
        """Straight on to a later day."""
        self.s.clock.now = self.s.clock.now.replace(hour=hour, minute=0) + timedelta(days=days)
        self.coach.tick()

    def day(self, days, hour=12):
        """The same, wearing the watch."""
        self.later(days, hour)
        self.wear()

    def on_the_phone(self):
        return [(r["title"], r["detail"], r["button"]) for r in self.sync()["reminders"]]


class WhoseWatchTests(Watch):
    def test_a_heart_rate_the_phone_measured_isnt_a_watch(self):
        self.watch(130, 80)
        self.wear(device="phone")
        self.assertIn("There’s nothing to do here", self.sade.get(f"{self.here}/watch").text)
        self.wear(ago=timedelta(minutes=5))
        self.assertIn("watch needs the cuff", self.sade.get(f"{self.here}/watch").text)


class CuffTests(Watch):
    def setUp(self):
        super().setUp()
        self.wear()
        self.watch(130, 80)
        self.page = f"{self.here}/watch"

    def test_done_moves_the_next_one_28_days_on(self):
        self.sade.post(self.page)
        self.assertIn("Mum’s watch is set up until 5 January", self.sade.get(self.page).text)
        self.day(24)  # 1 January
        self.assertEqual(self.on_the_phone(), [])
        self.day(1)  # 2 January: 3 days before
        self.assertEqual(self.on_the_phone(), [("Your watch needs the cuff again", "By 5 January, or it stops measuring blood pressure.", "Show me how")])
        self.folake.post(self.page)
        [there] = self.sync()["reminders"]
        self.assertEqual((there["title"], there["state"], there["detail"]), ("Your watch is set up again", "done", "Next by 30 January"))
        self.day(24)  # 26 January
        self.assertEqual(self.on_the_phone(), [])
        self.day(1)
        self.assertEqual(len(self.on_the_phone()), 1)

    def test_the_same_steps_every_day_until_it_is_due_and_then_only_the_home_screen(self):
        self.sade.post(self.page)
        self.day(24, 9)
        self.assertEqual(self.until(23), [])
        sent = self.until(23, days=6)
        self.assertEqual([at for at, _ in sent], [f"{d:02} {t}" for d in (2, 3, 4, 5) for t in ("10:10", "19:00")])
        self.wear()
        self.assertEqual([r["step"] for r in self.sync()["reminders"]], [1])
        self.assertIn("may have stopped", self.sync()["reminders"][0]["detail"])

    def test_both_reminders_share_the_one_sound(self):
        self.sade.post(self.page)
        self.day(25)
        self.remind("13:00")
        sent = self.until(23)
        self.assertEqual([at for at, _ in sent if at.endswith("19:00")], ["02 19:00"])
        self.assertEqual([at for at, _ in sent], ["02 13:10", "02 19:00"])

    def test_the_circle_sees_it_on_the_owners_page(self):
        self.sade.post(self.page)
        said = "Mum’s watch needs the cuff by 5 January"
        self.assertNotIn(said, self.sade.get(self.at).text)
        self.day(25)
        self.assertIn(said, self.sade.get(self.at).text)
        self.assertIn("Your watch needs the cuff by 5 January", self.folake.get(self.at).text)
        self.assertIn("Aunty’s watch needs the cuff by 5 January", self.tayo.get(self.at).text)
        page = self.tayo.get(self.page)
        self.assertIn("It was last done on 8 December", page.text)
        self.assertNotIn("It’s done", page.text)
        self.assertEqual(self.tayo.post(self.page).status, 403)

    def test_before_anyone_says_so_the_first_reading_is_the_latest_it_can_have_been(self):
        page = self.sade.get(self.page)
        self.assertIn("Mum’s watch needs the cuff by 5 January", page.text)
        self.assertIn("Nobody has said when it was last done", page.text)

    def test_once_someone_said_when_only_saying_so_again_moves_it(self):
        # The reading may be a cuff's, typed into Samsung Health.
        self.sade.post(self.page)
        self.day(30)  # 7 January
        self.watch(131, 81)
        self.assertEqual(len(self.on_the_phone()), 1)
        self.sade.post(self.page)
        self.assertEqual(self.sync()["reminders"][0]["state"], "done")

    def test_the_phone_doesn_t_give_a_guess_as_certain(self):
        self.day(25)
        self.assertEqual(self.on_the_phone()[0][1], "It stops measuring blood pressure by 5 January at the latest.")

    def test_if_nobody_ever_said_a_reading_after_the_28_days_shows_it_was_done_again(self):
        self.day(30)  # 7 January
        self.assertEqual(len(self.on_the_phone()), 1)
        self.watch(131, 81)
        self.assertEqual(self.on_the_phone(), [])
        page = self.sade.get(self.page)
        self.assertIn("by 4 February", page.text)
        self.assertIn("Nobody has said when it was last done", page.text)

    def test_with_a_watch_the_reading_ends_it_and_there_is_nothing_to_type(self):
        self.remind("17:00")
        self.until(17)
        [there] = self.sync()["reminders"]
        self.assertEqual((there["button"], there["page"], there["can_skip"]), (None, None, True))
        self.assertIn("use your watch. This goes away when the reading arrives.", there["detail"])

    def test_a_watch_that_has_run_out_isn_t_asked_to_measure(self):
        self.remind("09:00")
        self.day(30)
        there = {r["id"].split("-")[0]: r for r in self.sync()["reminders"]}
        self.assertIn("use your cuff", there["pressure"]["detail"])


class NoWatchTests(Watch):
    def silent(self):
        for who in (self.sade, self.folake, self.tayo):
            for path in (self.at, f"{self.here}/readings", self.here):
                self.assertNotIn("watch", who.get(path).text.lower(), path)
            page = who.get(f"{self.here}/watch")
            self.assertEqual((page.status, "watch" in page.text.lower()), (410, False))
        self.assertEqual(self.folake.post(f"{self.here}/watch").status, 410)
        self.assertEqual(self.sync()["reminders"], [])

    def test_with_typed_readings_only(self):
        self.save(138, 84)
        self.day(27)
        self.silent()

    def test_with_a_cuff_kept_in_samsung_health(self):
        # No heart rate from it: nobody wears a watch.
        self.watch(138, 84)
        self.later(27)
        self.silent()

    def test_with_a_watch_that_doesn_t_measure_blood_pressure(self):
        self.wear()
        self.day(27)
        self.silent()

    def test_with_another_app_s_readings(self):
        self.watch(138, 84, source="com.example.cuff")
        self.day(27)
        self.silent()

    def test_with_a_watch_that_was_given_up(self):
        self.watch(138, 84)
        self.wear()
        self.later(61)
        self.sade, self.tayo = self.browser(self.sade_id), self.browser(self.caregiver(owner_alias="Aunty"))
        self.silent()

    def test_with_the_module_off(self):
        self.watch(138, 84)
        self.day(27)
        self.sade.post(f"{self.at}/features", module="blood_pressure", on="0")
        self.assertEqual(self.sync()["reminders"], [])
        self.assertNotIn("watch", self.sade.get(self.at).text.lower())


if __name__ == "__main__":
    unittest.main()
