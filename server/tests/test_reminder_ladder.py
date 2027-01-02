"""How medicine reminders reach the owner (#133): what the phone is given and hands back, when a dose is missed, quiet hours, what is
spoken, and the settings."""
from tests.harness import Stream
from tests.test_medicines import TICKED, Medicines

DOSE = "1-202612082000"
MINE = "/people/mine/preferences"


class Syncing(Medicines):
    """Folake's phone reminds by itself: it has synced once."""

    def setUp(self):
        super().setUp()
        self.medication = self.coach.circle(self.circle).medication
        self.sync()

    def sync(self, answers=(), reached=(), **more):
        status, body = self.s.call("POST", "/medicines/sync", {"answers": list(answers), "reached": list(reached), **more}, token=self.phone)
        self.assertEqual(status, 200, body)
        return body

    def taken(self, hour, minute, dose=DOSE, step=None, taken=True):
        return {"dose": dose, "taken": taken, "at": self.s.clock.now.replace(hour=hour, minute=minute).isoformat(), "step": step}

    def time(self, plan=None):
        """What the phone is given for the first medicine's first time."""
        return (plan or self.sync())["medicines"][0]["times"][0]

    def row(self, columns="answer, answered_at, step, missed_at"):
        return self.medication._data.row("dose", columns, "due_local = '2026-12-08T20:00'")

    def quiet(self, start="19:00", end="07:00", voice="1"):
        return self.folake.post(MINE, voice=voice, quiet_start=start, quiet_end=end)


class PhoneTests(Syncing):
    def test_the_phone_gets_the_schedule_the_steps_and_what_to_say(self):
        self.add()
        plan = self.sync()
        (medicine,) = plan["medicines"]
        self.assertEqual({k: medicine[k] for k in ("id", "name", "strength", "how_many", "weekdays")},
                         {"id": 1, "name": "Amlodipine", "strength": "5 mg", "how_many": "1 tablet", "weekdays": "1234567"})
        self.assertEqual(medicine["times"], [{"time": "20:00", "steps": [[1, 0], [2, 10], [3, 20], [4, 30], [4, 40], [4, 60]], "missed_after": 70,
                                              "say": ["It’s time for your evening tablet: Amlodipine, one tablet."]}])
        self.assertEqual((plan["show_name"], plan["name"], plan["doses"]), (True, "Folake", []))

    def test_after_a_change_of_times_it_gets_the_first_and_last_day_of_each(self):
        self.add()
        version = self.medication.version
        m = self.medication.find(1)
        self.medication.change_times(1, self.sade_id, self.medication.new_times(m, ["08:00"], "1234567"))
        self.assertGreater(self.medication.version, version)
        (medicine,) = self.sync()["medicines"]
        self.assertEqual([(t["time"], t.get("from"), t.get("until")) for t in medicine["times"]],
                         [("08:00", "2026-12-09", None), ("20:00", None, "2026-12-08")])
        self.assertIn("morning", medicine["times"][0]["say"][0])
        self.until(12, days=2)
        self.assertEqual([t["time"] for t in self.sync()["medicines"][0]["times"]], ["08:00"])

    def test_a_new_time_in_quiet_hours_asks_whether_it_may_make_a_sound(self):
        at = self.add(times=("12:00",))
        self.quiet()
        form = {"time1": "21:00", **{f"day{d}": "1" for d in range(1, 8)}}
        page = self.sade.post(f"{at}/times", **form)
        self.assertIn("9 pm is in Mum’s quiet hours", page.text)
        shown = page.find('name="shown" value="([^"]+)"')
        self.sade.post(f"{at}/times/confirm", shown=shown, quiet_sound="1", **form)
        self.assertEqual(max(s for s, _ in self.time()["steps"]), 4)

    def test_a_dose_changed_from_in_quiet_hours_stays_quiet(self):
        self.add()
        self.quiet()
        self.until(20, 5)
        self.medication.change_times(1, self.sade_id, self.medication.new_times(self.medication.find(1), ["12:00"], "1234567"))
        old = next(t for t in self.sync()["medicines"][0]["times"] if t["time"] == "20:00")
        self.assertEqual(max(s for s, _ in old["steps"]), 2)

    def test_a_phone_that_reminds_by_itself_is_sent_no_plain_reminders(self):
        self.add()
        self.assertEqual(self.until(21), [])

    def test_an_answer_given_offline_counts_from_when_it_was_given(self):
        self.add()
        self.until(20, 40)
        plan = self.sync([self.taken(20, 12, step=2)])
        self.assertEqual(self.row(), ("taken", "2026-12-08T20:12:00.000Z", 2, None))
        self.assertEqual([(d["id"], d["answer"], d["asked"]) for d in plan["doses"]], [(DOSE, "taken", False)])

    def test_sending_it_twice_changes_nothing_and_undo_takes_it_back(self):
        self.add()
        self.until(20, 40)
        for _ in range(2):
            self.sync([self.taken(20, 12, step=2)])
        self.assertEqual(self.row()[1], "2026-12-08T20:12:00.000Z")
        plan = self.sync([self.taken(20, 41, taken=False)])
        self.assertEqual((self.row()[0], plan["doses"][0]["asked"]), (None, True))

    def test_an_answer_about_a_medicine_taken_off_the_list_doesnt_hold_up_the_others(self):
        at = self.add()
        self.add("Metformin")
        self.until(20, 5)
        self.sade.post(f"{at}/remove")
        self.sync([self.taken(20, 1, "9-202612082000"), self.taken(20, 2, "2-202612082000")])
        self.assertEqual([d["answer"] for d in self.sync()["doses"]], ["taken"])

    def test_the_answers_of_a_phone_ahead_of_the_scheduler_are_kept(self):
        self.add()
        self.until(19, 30)
        self.s.clock.now = self.s.clock.now.replace(hour=20, minute=0, second=20)
        self.sync([self.taken(20, 0, step=1)])
        self.assertEqual(self.row()[0], "taken")

    def test_what_isnt_an_answer_is_refused(self):
        for wrong in ({"answers": [{"dose": DOSE}]}, {"answers": "x"}, {"answers": [self.taken(20, 0, step=5)]}, {"reached": [{"dose": DOSE}]},
                      {"answers": [{**self.taken(20, 0), "at": "noon"}]}, {"zone": "Mars"}):
            self.assertEqual(self.s.call("POST", "/medicines/sync", wrong, token=self.phone)[0], 400, wrong)

    def test_paused_removed_or_switched_off_it_isnt_reminded_of(self):
        at = self.add()
        self.sade.post(f"{at}/pause", on="1")
        self.assertEqual(self.sync()["medicines"], [])
        self.sade.post(f"{at}/pause", on="0")
        self.assertEqual(len(self.sync()["medicines"]), 1)
        self.sade.post(f"{self.at}/features", module="medication", on="0")
        self.assertEqual(self.sync()["medicines"], [])

    def test_the_open_stream_tells_the_phone_to_ask_again(self):
        at = self.add()
        with Stream(self.s, self.phone) as stream:
            stream.backlog()
            self.sade.post(f"{at}/pause", on="1")
            while stream.next() != {"comment": "doses"}:
                pass


class MissedTests(Syncing):
    def missed(self):
        """When the 20:00 dose was found missed, as HH:MM."""
        at = self.row("missed_at")
        return at[0] and at[0][11:16]

    def test_missed_70_minutes_after_it_was_due(self):
        self.add()
        self.until(21, 5)
        self.sync(reached=[{"dose": DOSE, "step": 4}])
        self.until(21, 9)
        self.assertIsNone(self.missed())
        self.s.clock.now = self.s.clock.now.replace(hour=21, minute=11)
        self.sync()
        self.coach.tick()
        self.assertEqual((self.missed(), self.row("step")), ("21:11", (4,)))

    def test_with_each_step_switched_off(self):
        self.add()
        for chosen, after in (({"highest": "sound"}, 50), ({"highest": "lock_screen"}, 60), ({"highest": "lock_screen", "wait_quiet": 30}, 30),
                              ({"highest": "spoken_alarm", "sound_after": 60, "speak_after": 30, "wait_spoken": 60}, 180)):
            self.medication.set_reminders(chosen)
            self.assertEqual(self.time()["missed_after"], after, chosen)

    def test_nobody_hears_before_the_phone_could_send_its_answer(self):
        at = self.add()
        self.sade.post(f"{at}/dont-skip", on="1")
        self.until(20, 5)
        self.sync()
        # Offline from here: taken at 20:15, which the server can't know.
        self.until(22, 30)
        self.assertIsNone(self.missed())
        self.assertIn("No alerts about", self.sade.get(f"{self.at}/missed").text)
        self.sync([self.taken(20, 15, step=2)])
        self.until(23, 50)
        self.assertEqual((self.row()[0], self.missed()), ("taken", None))
        self.assertIn("No alerts about", self.sade.get(f"{self.at}/missed").text)

    def test_a_phone_that_stays_silent_is_waited_for_and_the_dose_is_missed_once_it_is_back(self):
        at = self.add()
        self.sade.post(f"{at}/dont-skip", on="1")
        self.until(20, 5)
        self.sync()
        self.until(12, days=3)
        self.assertIsNone(self.missed())
        self.assertIn("No alerts about", self.sade.get(f"{self.at}/missed").text)
        self.sync(reached=[{"dose": DOSE, "step": 4}])
        self.coach.tick()
        self.assertEqual(self.missed(), "12:00")
        # One marked "don't skip" alerts also about a dose from days before.
        self.assertIn("Mum hasn’t answered 3 reminders", self.sade.get(f"{self.at}/missed").text)

    def test_the_alert_says_when_the_phone_fell_silent_after_it(self):
        at = self.add()
        self.sade.post(f"{at}/dont-skip", on="1")
        self.until(21, 15)
        self.sync()
        self.until(23, 20)
        self.assertIn("Mum’s phone hasn’t sent anything since 9:20 pm today, so an answer may be waiting on it.",
                      self.sade.get(f"{self.at}/missed").text)

    def test_after_the_server_was_down_the_phone_gets_its_chance_first(self):
        at = self.add()
        self.sade.post(f"{at}/dont-skip", on="1")
        self.sync()
        self.s.clock.now = self.s.clock.now.replace(hour=23, minute=30)
        self.coach.tick()
        self.assertIsNone(self.missed())
        # The phone did ask, though the server wasn't there.
        self.sync(reached=[{"dose": DOSE, "step": 4}])
        self.s.clock.advance(minutes=11)
        self.sync()
        self.coach.tick()
        self.assertEqual(self.missed(), "23:41")

    def test_an_old_undo_doesnt_wipe_what_a_caregiver_found_out_since(self):
        at = self.add()
        self.sade.post(f"{at}/dont-skip", on="1")
        self.until(21, 15)
        self.sync()
        self.until(23, 20)
        self.sade.post(f"{self.at}/missed", answer="check", alert="1")
        self.sade.post(f"{self.at}/missed", answer="taken", alert="1", count="1")
        self.assertEqual(self.row()[0], "taken")
        self.sync([self.taken(20, 3, taken=False)])
        self.assertEqual(self.row()[0], "taken")

    def test_undone_later_there_is_time_to_answer_before_it_is_missed(self):
        self.add()
        self.until(20, 5)
        self.sync([self.taken(20, 5, step=1)])
        self.until(22)
        self.sync([self.taken(22, 0, taken=False)])
        self.coach.tick()
        self.assertIsNone(self.missed())
        self.s.clock.advance(minutes=11)
        self.sync()
        self.coach.tick()
        self.assertEqual(self.missed(), "22:11")

    def test_changing_the_times_later_doesnt_unmiss_a_dose(self):
        self.add()
        self.until(21, 5)
        self.s.clock.now = self.s.clock.now.replace(hour=21, minute=11)
        self.sync()
        self.coach.tick()
        self.medication.set_reminders({"wait_spoken": 60})
        self.coach.tick()
        self.assertEqual(self.missed(), "21:11")

    def test_a_new_phone_that_doesnt_remind_by_itself_is_sent_plain_ones(self):
        self.add()
        self.phone = self.token(self.owner)
        self.assertEqual(len(self.until(21)), 3)


class QuietHoursTests(Syncing):
    QUIET, FULL = [[1, 0], [2, 10]], 6

    def test_adding_one_due_in_quiet_hours_asks_and_no_keeps_it_on_the_screen(self):
        self.quiet()
        page = self.draft()
        self.assertIn("8 pm is in Mum’s quiet hours.", page.text)
        self.assertIn("Make a sound at 8 pm", page.text)
        self.assertEqual(self.check(page, **TICKED).status, 200)
        self.assertEqual((self.time()["steps"], self.time()["missed_after"]), (self.QUIET, 60))

    def test_yes_makes_it_sound_and_it_can_be_changed_later(self):
        self.quiet()
        page = self.check(self.draft(), **TICKED, quiet_sound="1")
        at = page.path.removesuffix("/count")
        self.assertEqual(len(self.time()["steps"]), self.FULL)
        self.assertIn("Yes, at 8 pm", self.sade.get(at).text)
        self.sade.post(f"{at}/quiet", on="0")
        self.assertEqual(self.time()["steps"], self.QUIET)
        self.assertIn("stopped Amlodipine 5 mg making a sound in quiet hours", self.tayo.get(f"{self.at}/changes").text)
        self.assertEqual(self.tayo.post(f"{at}/quiet", on="1").status, 403)

    def test_only_the_doses_in_quiet_hours_are_quiet(self):
        self.quiet()
        self.check(self.draft(times=("12:00", "20:00")), **TICKED)
        noon, evening = self.sync()["medicines"][0]["times"]
        self.assertEqual((len(noon["steps"]), evening["steps"]), (self.FULL, self.QUIET))

    def test_outside_them_nobody_is_asked(self):
        self.quiet("22:00")
        self.assertNotIn("quiet hours", self.draft().text)

    def test_quiet_hours_set_while_checking_are_asked_about(self):
        page = self.draft()
        self.quiet()
        page = self.check(page, **TICKED)
        self.assertEqual(page.status, 400)
        self.assertIn("Make a sound at 8 pm", page.text)

    def test_setting_quiet_hours_over_a_dose_says_it_wont_make_a_sound(self):
        self.add()
        page = self.quiet()
        self.assertIn("These medicines won’t make a sound", page.text)
        self.assertIn("Amlodipine 5 mg, 8 pm: no sound, only shown", self.folake.get(MINE).text)
        self.assertEqual(self.time()["steps"], self.QUIET)
        self.folake.post(f"{self.list}/1/quiet", on="1")
        self.assertEqual(self.quiet().path, "/")


class SpokenTests(Syncing):
    def test_the_model_is_told_the_name_how_many_and_the_part_of_the_day_only_and_its_good_sentences_are_spoken(self):
        self.add(times=("08:00", "20:00"))
        for _ in range(3):
            self.coach.tick()
        self.assertEqual(self.s.model.reminders, [("Amlodipine", "one tablet", "morning"), ("Amlodipine", "one tablet", "evening")])
        # The one about "the white one" isn't used.
        self.assertEqual([t["say"] for t in self.sync()["medicines"][0]["times"]],
                         [[f"Good {part}. It’s time for Amlodipine, one tablet."] for part in ("morning", "evening")])

    def test_without_the_yes_to_ai_no_name_is_sent_and_the_fixed_sentence_is_spoken(self):
        self.add()
        self.coach.tick()
        self.ask(self.phone, "POST", "/consent", {"answers": [{"about": "ai_photos", "agreed": False}]})
        fixed = ["It’s time for your evening tablet: Amlodipine, one tablet."]
        self.assertEqual(self.time()["say"], fixed)
        self.add("Metformin")
        self.coach.tick()
        self.assertEqual([m["times"][0]["say"][0] for m in self.sync()["medicines"]], [fixed[0], fixed[0].replace("Amlodipine", "Metformin")])
        self.assertEqual([name for name, *_ in self.s.model.reminders], ["Amlodipine"])

    def test_a_model_that_fails_or_writes_nothing_usable_isnt_asked_every_minute(self):
        self.add()
        for how in ({"fail": True}, {"fail": False, "sentences": ["Take two of the round ones."]}):
            vars(self.s.model).update(how, reminders=[])
            for _ in range(3):
                self.coach.tick()
            self.assertEqual(len(self.s.model.reminders), 1, how)
            self.assertIn("It’s time for your evening tablet", self.time()["say"][0])
            self.s.clock.advance(hours=6)

    def test_text_only_never_speaks_and_nothing_is_written(self):
        self.folake.post(MINE, voice="0", quiet_start="", quiet_end="")
        self.add()
        self.coach.tick()
        self.assertEqual((self.time()["steps"], self.time()["missed_after"]), ([[1, 0], [2, 10], [3, 20]], 50))
        self.assertEqual(self.s.model.reminders, [])
        page = self.sade.get(f"{self.at}/reminders")
        self.assertIn("Mum chose text only, so nothing speaks", page.text)
        self.assertNotIn("Choose text or voice", page.text)

    def test_an_owner_who_chose_text_only_has_a_link_to_change_it_and_comes_back(self):
        self.folake.post(MINE, voice="0", quiet_start="", quiet_end="")
        for page in ("reminders", "reminders/times"):
            page = self.folake.get(f"/people/mine/{page}")
            self.assertIn("You chose text only, so nothing speaks.", page.text)
            self.assertNotIn("under “", page.text)
            link = page.find('href="([^"]+)">Choose text or voice')
        there = self.folake.get(link)
        self.assertEqual((there.status, there.find('class="back" href="([^"]+)"')), (200, f"{self.at}/reminders"))
        sent = {"voice": "1", "quiet_end": "", "from": there.find('name="from" value="([^"]+)"')}
        # Also after times that can't be right.
        again = self.folake.post(MINE, quiet_start="22:00", **sent)
        self.assertEqual((again.status, again.find('name="from" value="([^"]+)"')), (400, "reminders"))
        self.assertEqual(self.folake.post(MINE, quiet_start="", **sent).path, f"{self.at}/reminders")


class SettingsTests(Syncing):
    def test_how_far_they_go_and_whether_the_name_shows(self):
        self.add()
        page = self.folake.get("/people/mine/reminders")
        self.assertIn("My reminders", page.text)
        self.assertIn("Also speak out loud", page.text)
        self.assertEqual(self.sade.post(f"{self.at}/reminders", highest="sound", show_name="0").path, self.at)
        self.assertEqual((self.time()["missed_after"], self.sync()["show_name"]), (50, False))
        text = self.tayo.get(f"{self.at}/changes").text
        self.assertIn("zz-alias changed Grandma’s medicine reminders", text)
        self.assertIn("How far they go with a sound, was spoken out loud.", text)

    def test_the_alarm_fills_the_screen_unless_someone_turns_that_off(self):
        self.add()
        self.assertIs(self.sync()["full_screen"], True)
        self.assertIn("Lights up and fills the screen", self.folake.get("/people/mine/reminders").text)
        self.sade.post(f"{self.at}/reminders", highest="spoken_alarm", show_name="1", full_screen="0")
        self.assertIs(self.sync()["full_screen"], False)
        self.assertIn("When it speaks out loud a notification only, was fills the screen.", self.tayo.get(f"{self.at}/changes").text)
        self.sade.post(f"{self.at}/reminders", highest="spoken_alarm", show_name="0")  # a page from before this
        self.assertIs(self.medication.reminders()["full_screen"], False)

    def test_an_alarm_that_never_speaks_fills_no_screen(self):
        self.add()
        self.sade.post(f"{self.at}/reminders", highest="sound", show_name="1", full_screen="1")
        self.assertIs(self.sync()["full_screen"], False)

    def test_the_times_and_the_wait_before_not_answered(self):
        self.add()
        at = f"{self.at}/reminders/times"
        self.assertIn("Now that is 70 minutes after it’s due", self.sade.get(at).text)
        self.sade.post(at, sound_after="0", speak_after="5", wait_spoken="20")
        self.assertEqual((self.time()["steps"], self.time()["missed_after"]), ([[1, 0], [3, 0], [4, 5], [4, 15], [4, 35]], 55))
        self.sade.post(at, sound_after="0", speak_after="0", wait_spoken="20")
        self.assertIn("How long after the sound does it count as not answered?", self.sade.get(at).text)
        self.sade.post(at, sound_after="0", speak_after="0", wait_sound="10")
        self.assertEqual((self.time()["steps"], self.time()["missed_after"]), ([[1, 0], [3, 0]], 10))
        self.sade.post(f"{self.at}/reminders", highest="lock_screen", show_name="1")
        page = self.sade.get(at)
        self.assertNotIn('name="sound_after"', page.html)
        self.sade.post(at, wait_quiet="30")
        self.assertEqual((self.time()["steps"], self.time()["missed_after"]), ([[1, 0], [2, 10]], 30))

    def test_what_cant_be_chosen_is_refused_and_other_caregivers_cant_choose(self):
        before = self.medication.reminders()
        for path, wrong in (("/reminders", {"highest": "louder", "show_name": "1"}), ("/reminders", {"highest": "sound"}),
                            ("/reminders/times", {"sound_after": "7"}), ("/reminders/times", {"sound_after": "x"})):
            self.assertIn(self.sade.post(self.at + path, **wrong).status, (400, 404), wrong)
        for path in ("/reminders", "/reminders/times"):
            self.assertEqual((self.tayo.get(self.at + path).status, self.tayo.post(self.at + path).status), (403, 403))
        self.assertEqual(self.medication.reminders(), before)
        self.assertNotIn(f"{self.at}/reminders", self.tayo.get(self.at).html)


if __name__ == "__main__":
    import unittest
    unittest.main()
