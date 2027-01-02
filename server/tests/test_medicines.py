"""Medicines: the list and who changes it, reminders and answers, and what is left (#56)."""
import re
from datetime import timedelta

from coach import engine
from coach.model import MedicineLabel
from tests.harness import Browser, Stream
from tests.test_setup_pages import Pages

JPEG = b"\xff\xd8\xff\xe0 a photo of a pack"
TICKED = {f"line{i}": "1" for i in range(4)}


class Medicines(Pages):
    """Folake owns the circle and uses the app; Sade is her primary caregiver, and Tayo another caregiver, both in a browser. It is
    Tuesday 8 December 2026, 15:00 where Folake is (UTC)."""

    def setUp(self):
        super().setUp()
        self.confirm(self.say("stroke"), "medication")
        self.tayo_id = self.caregiver(owner_alias="Grandma")
        self.tayo = self.browser(self.tayo_id)
        self.list = f"{self.at}/medicines"

    def draft(self, name="Amlodipine", times=("20:00",), days="1234567", by=None, **more):
        """Types one in; answers the page to check it on."""
        page = (by or self.sade).post(f"{self.list}/add", **{"name": name, "strength": "5 mg", "amount": "1", "unit": "tablet", **more},
                                      **{f"time{i}": t for i, t in enumerate(times, 1)}, **{f"day{d}": "1" for d in days})
        self.assertEqual(page.status, 200, page.text)
        return page

    def check(self, page, by=None, **ticks):
        return (by or self.sade).post(page.path, shown=page.find('name="shown" value="([^"]+)"'), **(ticks or TICKED))

    def add(self, *args, left=None, **more):
        """A medicine with its reminders started; answers its page's path."""
        page = self.check(self.draft(*args, **more))
        self.assertTrue(page.path.endswith("/count"), page.text)
        at = page.path.removesuffix("/count")
        if left is not None:
            self.assertEqual(self.sade.post(f"{at}/count", amount=str(left)).status, 200)
        return at

    def until(self, hour, minute=0, days=0):
        """Moves the clock there, with the scheduler running. Answers the notifications sent."""
        to = self.s.clock.now.replace(hour=hour, minute=minute) + timedelta(days=days)
        sent = []
        while self.s.clock.now < to:
            self.step()
            sent += self.coach.tick()
        return [n for n in sent if n["kind"] == "medicine"]

    def step(self):
        """On to the next 5 minutes while a dose is being reminded of, the next 10 for hours after, as alerts go on, or the next
        half hour."""
        now, medication = self.s.clock.now, self.coach.circle(self.circle).medication
        lately = medication.doses(now - timedelta(hours=4))
        if any(d.due > now - timedelta(minutes=65) for d in lately):
            every = 5
        else:
            every = 10 if lately or any(m.schedule.between(now, now + timedelta(minutes=30)) for m in medication.confirmed()) else 30
        self.s.clock.advance(minutes=every - now.minute % every)

    def today(self):
        return self.ask(self.phone, "GET", "/medicines")[1]

    def took(self, what="taken"):
        """Folake answers the last dose she was reminded of."""
        (dose,) = [d for d in self.today()["doses"]][-1:]
        status, body = self.ask(self.phone, "POST", f"/doses/{dose['id']}/{what}", {})
        self.assertEqual(status, 200, body)
        return body


class ListTests(Medicines):
    def test_nothing_starts_until_every_line_is_checked(self):
        page = self.draft()
        self.assertIn("Is each line the same as on the pack?", page.text)
        self.assertIn("When: Every day at 8 pm", page.text)
        page = self.check(page, line0="1", line1="1")
        self.assertEqual((page.status, "2 lines left to check" in page.text), (400, True))
        self.assertEqual(self.until(21), [])
        self.assertEqual(self.today()["medicines"], [])
        self.check(self.sade.get(page.path))
        self.assertEqual([n["title"] for n in self.until(20, 5, days=1)], ["Time for Amlodipine"])

    def test_correcting_something_clears_the_ticks_and_old_ones_dont_count(self):
        page = self.draft()
        shown = page.find('name="shown" value="([^"]+)"')
        edit = page.path.replace("check", "edit")
        self.assertIn('value="20:00"', self.sade.get(edit).html)
        corrected = self.sade.post(edit, name="Amlodipine", strength="10 mg", amount="1", unit="tablet", time1="20:00", day1="1")
        self.assertIn("When: Monday at 8 pm", corrected.text)
        self.assertNotIn("checked", corrected.html.split("<main>")[1].split("Correct something")[0].replace("you’ve checked", ""))
        page = self.sade.post(page.path, shown=shown, **TICKED)
        self.assertIn("Someone corrected this", page.text)
        self.assertEqual(self.today()["medicines"], [])

    def test_a_line_that_isnt_filled_in_cant_be_checked_but_a_strength_can_be_blank(self):
        page = self.draft(times=())
        self.assertIn("When: not filled in", page.text)
        self.assertNotIn('name="shown"', page.html)
        self.assertEqual(self.sade.post(page.path, **TICKED).status, 400)
        self.add("Cough syrup", strength="", unit="ml", amount="7,5")
        self.assertEqual(self.today()["medicines"][0]["how_many"], "7.5 ml")

    def test_a_checked_one_doesnt_change_any_more(self):
        at = self.add()
        self.assertEqual(self.sade.get(f"{at}/edit").status, 410)
        self.assertEqual(self.sade.post(f"{at}/edit", name="Other", amount="9", unit="tablet", time1="08:00", day1="1").status, 410)
        self.assertEqual(self.today()["medicines"][0]["name"], "Amlodipine 5 mg")

    def test_only_the_owner_and_primary_caregivers_change_them_and_everyone_sees_them(self):
        at = self.add()
        page = self.tayo.get(self.list)
        self.assertIn("Grandma’s medicines", page.text)
        self.assertIn("Amlodipine 5 mg", page.text)
        self.assertNotIn("Type one in", page.text)
        self.assertNotIn("Take it off", self.tayo.get(at).text)
        for path in ("/add", "/photo", f"{at.removeprefix(self.list)}/bought", f"{at.removeprefix(self.list)}/remove"):
            self.assertEqual(self.tayo.get(self.list + path).status, 403, path)
        for path, sent in (("/pause", {"on": "1"}), ("/dont-skip", {"on": "1"}), ("/count", {"amount": "5"}), ("/remove", {}), ("/refill", {"days": "3"})):
            self.assertEqual(self.tayo.post(at + path, **sent).status, 403, path)
        self.draft("Folake’s own", by=self.folake)
        self.assertIn("My medicines", self.folake.get("/people/mine/medicines").text)

    def test_values_that_cant_be_right_are_refused_and_what_was_typed_stays(self):
        good = {"name": "A", "amount": "1", "unit": "tablet", "time1": "08:00", "day1": "1"}
        for wrong in ({"amount": "one"}, {"amount": "0"}, {"amount": "1e9"}, {"unit": "spoon"}, {"time1": "25:00"}, {"name": "x" * 81}):
            page = self.sade.post(f"{self.list}/add", **{**good, **wrong})
            self.assertEqual(page.status, 400, wrong)
            self.assertIn('name="name"', page.html)
        self.assertIn("None yet", self.sade.get(self.list).text)

    def test_what_is_typed_shows_as_text(self):
        page = self.draft("<b>x</b>\"'")
        self.assertNotIn("<b>x", page.html)
        self.assertNotIn("<b>x", self.sade.get(self.list).html)

    def test_the_circle_can_see_who_changed_what(self):
        at = self.add(left=30)
        self.folake.post(f"{at}/pause", on="1")
        self.sade.post(f"{at}/bought", amount="60")
        text = self.tayo.get(f"{self.at}/changes").text
        for line in ("zz-alias started reminders for Amlodipine 5 mg", "counted what’s left of Amlodipine 5 mg: 30 tablets",
                     "Grandma paused Amlodipine 5 mg", "added 60 tablets bought of Amlodipine 5 mg"):
            self.assertIn(line, text)

    def test_another_circles_medicine_is_out_of_reach(self):
        self.add()
        other = self.coach.new_circle("Bola", confirmed=True)
        bola = self.app(self.token(self.owner_of(other)))
        self.assertEqual(bola.get(self.list).status, 404)
        self.assertEqual(bola.get("/people/mine/medicines/1").status, 410)
        self.assertIn("None yet", bola.get("/people/mine/medicines").text)

    def test_switched_off_there_are_no_pages_and_no_reminders(self):
        self.add(left=5)
        self.coach.tick()
        self.assertTrue([t for t in self.to_dos() if t.startswith("refill-")])
        self.sade.post(f"{self.at}/features", module="medication", on="0")
        self.assertEqual(self.sade.get(self.list).status, 409)
        self.assertNotIn("Features", self.tayo.get(self.list).text)
        self.assertEqual(self.until(21), [])
        self.assertEqual((self.today()["medicines"], self.to_dos()), ([], []))
        # On again, what was due meanwhile isn't asked about.
        self.sade.post(f"{self.at}/features", module="medication", on="1")
        self.assertEqual(self.until(22), [])
        self.assertEqual(self.today()["doses"], [])

    def test_switched_off_a_link_opens_features_and_going_back_leads_to_the_medicines(self):
        self.folake.post(f"{self.at}/features", module="medication", on="0")
        page = self.folake.get(self.list)
        self.assertIn("Medicines are switched off", page.text)
        features = self.folake.get(page.find('href="([^"]+)">Open Features'))
        self.assertEqual(features.find('class="back" href="([^"]+)"'), self.list)
        on = self.folake.post(f"{self.at}/features", module="medication", on="1", **{"from": features.find('name="from" value="([^"]+)"')})
        self.assertEqual(on.find('class="back" href="([^"]+)"'), self.list)
        self.assertEqual(self.folake.get(self.list).status, 200)
        # Opened any other way, or with a name that isn't one of these pages, back is Home.
        for query in ("", "?from=", "?from=//evil.example"):
            self.assertEqual(self.folake.get(f"{self.at}/features{query}").find('class="back" href="([^"]+)"'), "/")


class NewTimesTests(Medicines):
    """Changing when a medicine is taken (#150)."""

    def next(self, at, *times, days="1234567", by=None):
        """Sends the form; answers the page to check."""
        return (by or self.sade).post(f"{at}/times", **{f"time{i}": t for i, t in enumerate(times, 1)}, **{f"day{d}": "1" for d in days})

    def confirm_it(self, page, by=None, **more):
        """Presses the check page's button."""
        form = page.html.split("/times/confirm")[1].split("</form>")[0]
        hidden = dict(re.findall(r'type="hidden" name="([^"]+)" value="([^"]*)"', form))
        return (by or self.sade).post(f"{page.path.split('/times')[0]}/times/confirm", **{**hidden, **more})

    def change(self, at, *times, **more):
        page = self.confirm_it(self.next(at, *times, **more))
        self.assertEqual((page.status, page.path), (200, at), page.text)
        return page

    def due(self):
        """Every dose there is, by its time."""
        return [d.due_local[5:] for d in self.coach.circle(self.circle).medication.doses(self.s.clock.now - timedelta(days=20))]

    def test_one_form_and_one_check_change_it_and_the_rest_stays(self):
        at = self.add(times=("08:00",), left=30)
        self.sade.post(f"{at}/dont-skip", on="1")
        self.until(9, days=1)
        self.took()
        form = self.sade.get(f"{at}/times")
        self.assertIn('value="08:00"', form.html)
        self.assertEqual(form.html.count("checked>"), 7)
        page = self.next(at, "09:00")
        for line in ("Now: Every day at 8 am", "New: Every day at 9 am", "Today’s dose was taken, so the new times start tomorrow, at 9 am"):
            self.assertIn(line, page.text)
        self.assertEqual(self.today()["medicines"][0]["when"], "Every day at 8 am")
        page = self.confirm_it(page)
        for line in ("Every day at 9 am", "These times start tomorrow", "29 tablets left", "On: you’re told after 1"):
            self.assertIn(line, page.text)
        self.until(10, days=1)
        self.assertEqual(self.due(), ["12-09T08:00", "12-10T09:00"])
        self.assertIn("28 tablets left", self.sade.get(at).text)

    def test_today_keeps_its_time_if_the_new_one_is_over(self):
        at = self.add()
        self.assertIn("Today’s dose stays at 8 pm. The new times start tomorrow, at 8 am.", self.next(at, "08:00").text)
        self.assertIn("Today it’s still at 8 pm. These times start tomorrow.", self.change(at, "08:00").text)
        self.assertEqual([n["title"] for n in self.until(20, 5)], ["Time for Amlodipine"])
        self.until(21, days=2)
        self.assertEqual(self.due(), ["12-08T20:00", "12-09T08:00", "12-10T08:00"])

    def test_a_dose_that_is_due_keeps_its_reminder_and_can_be_answered(self):
        at = self.add()
        self.until(20, 5)
        self.assertIn("Today’s dose has been, so", self.next(at, "21:00").text)
        self.change(at, "21:00")
        self.assertEqual(len(self.until(20, 40)), 2)
        self.assertEqual([d["answer"] for d in self.took()["doses"]], ["taken"])
        self.until(22)
        self.assertEqual(self.due(), ["12-08T20:00"])

    def test_one_taken_early_isnt_asked_for_again_until_it_is_undone(self):
        at = self.add(times=("17:00",))
        dose = self.today()["next"][0]["id"]
        self.assertEqual(self.ask(self.phone, "POST", f"/doses/{dose}/taken", {})[0], 200)
        self.change(at, "21:00")
        self.assertEqual(self.today()["next"][0]["due"][:16], "2026-12-09T21:00")
        self.ask(self.phone, "POST", f"/doses/{dose}/undo", {})
        self.assertEqual(self.today()["next"][0]["id"], dose)
        self.until(22)
        self.assertEqual(self.due(), ["12-08T17:00"])

    def test_other_days_ask_for_the_first_one_and_nothing_comes_before_it(self):
        at = self.add(times=("08:00",), days="2")
        page = self.next(at, "08:00", days="4")
        self.assertIn("When is the first dose on the new days?", page.text)
        for day in ("Thursday 10 December", "Thursday 17 December", "Thursday 24 December"):
            self.assertIn(day, page.text)
        self.assertNotIn(" checked", page.html.split("<main>")[1])
        for wrong in ({}, {"first_day": "2026-12-11"}):
            again = self.confirm_it(page, **wrong)
            self.assertEqual(again.status, 400)
        self.assertEqual(self.today()["medicines"][0]["when"], "Tuesday at 8 am")
        self.confirm_it(page, first_day="2026-12-17")
        self.assertIn("These times start on Thursday 17 December", self.sade.get(at).text)
        self.until(9, days=9)
        self.assertEqual(self.due(), ["12-17T08:00"])

    def test_what_cant_be_right_or_is_the_same_changes_nothing(self):
        at = self.add()
        self.assertIn("These are the times it has now", self.next(at, "20:00").text)
        for times, days in (((), "1234567"), (("20:00",), ""), (("25:00",), "1")):
            self.assertEqual(self.next(at, *times, days=days).status, 400)
        self.assertEqual(self.sade.post(f"{at}/times/confirm", time1="21:00", day1="1").status, 400)
        self.assertEqual(self.today()["medicines"][0]["when"], "Every day at 8 pm")

    def test_what_was_checked_doesnt_count_once_it_would_do_something_else(self):
        at = self.add()
        page = self.next(at, "21:00")
        self.assertIn("start today, at 9 pm", page.text)
        self.until(20, 5)
        again = self.confirm_it(page)
        self.assertEqual(again.status, 400)
        self.assertIn("This has changed since", again.text)
        self.assertIn("start tomorrow, at 9 pm", again.text)
        self.assertEqual(self.confirm_it(again).path, at)

    def test_only_the_owner_and_primary_caregivers_can_and_everyone_sees_it_in_the_record(self):
        at = self.add()
        self.assertNotIn("Change the times", self.tayo.get(at).text)
        self.assertEqual(self.tayo.get(f"{at}/times").status, 403)
        for path in ("times", "times/confirm"):
            self.assertEqual(self.tayo.post(f"{at}/{path}", time1="21:00", day1="1").status, 403)
        self.change(at, "21:00", by=None)
        text = self.tayo.get(f"{self.at}/changes").text
        self.assertIn("zz-alias changed the times of Amlodipine 5 mg", text)
        self.assertIn("Every day at 9 pm, was every day at 8 pm.", text)

    def test_twice_a_day_runs_out_sooner_and_says_so(self):
        at = self.add(times=("08:00",), left=10)
        self.assertIn("What’s left will last about 5 days, not about 10 days", self.next(at, "08:00", "20:00").text)
        self.change(at, "08:00", "20:00")
        self.coach.tick()
        self.assertIn("Amlodipine runs out in about", str(self.ask(self.phone, "GET", "/reminders")[1]))

    def test_paused_it_can_change_and_stays_paused(self):
        at = self.add()
        self.sade.post(f"{at}/pause", on="1")
        self.assertIn("It’s paused, so there are no reminders", self.next(at, "21:00").text)
        self.change(at, "21:00")
        self.until(22)
        self.assertEqual(self.due(), [])


class PhotoTests(Medicines):
    def test_what_the_photo_says_reminds_of_nothing_until_a_person_has_checked_it(self):
        self.s.clock.now = self.s.clock.now.replace(hour=7)
        page = self.sade.upload(f"{self.list}/photo", JPEG)
        self.assertIn("Name: Lisinopril", page.text)
        self.assertIn("The label says: “Take ONE tablet at 8 am”", page.text)
        self.assertEqual(self.s.model.photos, [(JPEG, "image/jpeg")])
        self.assertEqual((self.until(9), self.today()["medicines"], self.today()["doses"]), ([], [], []))
        self.assertIn("Not checked yet. Reminders haven’t started", self.sade.get(self.list).text)
        self.assertNotIn("Lisinopril", self.tayo.get(self.list).text)
        self.check(page)
        self.assertEqual(len(self.until(8, 5, days=1)), 1)

    def test_a_prescription_with_several_gives_each_its_own_check(self):
        self.s.model.labels = [MedicineLabel("A", "1 mg", 1, "tablet", ("08:00",)), MedicineLabel("B", directions="Twice daily")]
        page = self.sade.upload(f"{self.list}/photo", JPEG)
        self.assertEqual(page.path, self.list)
        self.assertEqual(page.text.count("Not checked yet"), 2)
        b = self.sade.get(page.find(r'href="([^"]+/2/check)"'))
        self.assertIn("When: not filled in", b.text)
        self.assertIn("“Twice daily”", b.text)

    def test_what_cant_be_right_is_left_blank(self):
        self.s.model.labels = [MedicineLabel("A", "1 mg", 5000, "spoon", ("noon",))]
        page = self.sade.upload(f"{self.list}/photo", JPEG)
        self.assertIn("Name: A", page.text)
        self.assertIn("How many: not filled in", page.text)

    def test_no_photo_goes_anywhere_when_the_owner_said_no_to_ai(self):
        self.ask(self.phone, "POST", "/consent", {"answers": [{"about": "ai_photos", "agreed": False}]})
        self.assertNotIn("photo", self.sade.get(self.list).text)
        self.assertTrue(self.sade.get(f"{self.list}/photo").path.endswith("/add"))
        page = self.sade.upload(f"{self.list}/photo", JPEG)
        self.assertEqual((self.s.model.photos, page.path.endswith("/check")), ([], False))
        self.draft()

    def test_a_photo_that_cant_be_read_can_be_tried_again(self):
        self.s.model.fail = True
        page = self.sade.upload(f"{self.list}/photo", JPEG)
        self.assertEqual((page.status, "couldn’t be read" in page.text), (422, True))
        for sent in (b"", b"GIF89a"):
            self.assertIn("Choose a photo first", self.sade.upload(f"{self.list}/photo", sent).text)

    def test_the_photo_isnt_kept_and_a_stranger_cant_send_one(self):
        self.sade.upload(f"{self.list}/photo", JPEG)
        self.assertNotIn("a photo of a pack", repr(self.dump()))
        big = JPEG + b"x" * 100_000
        self.assertEqual(self.sade.upload(f"{self.list}/photo", big).status, 200)
        self.assertEqual(Browser(self.s).upload(f"{self.list}/photo", big).status, 413)


class ReminderTests(Medicines):
    def test_a_dose_is_reminded_three_times_on_the_owners_phone_whatever_the_hour(self):
        self.ask(self.phone, "PUT", "/settings/sleep", {"bedtime": "19:00", "wake": "23:00"})
        self.add()
        sent = self.until(21)
        self.assertEqual([(n["time"][11:16], n["title"], n["body"], n["dose"]) for n in sent],
                         [(at, "Time for Amlodipine", "5 mg. 1 tablet.", "1-202612082000") for at in ("20:00", "20:10", "20:30")])

    def test_taken_ends_them_and_undo_brings_them_back(self):
        self.add()
        self.until(20)
        self.assertEqual(self.took()["doses"][0]["answer"], "taken")
        self.assertEqual(self.until(20, 15), [])
        self.assertIsNone(self.took("undo")["doses"][0]["answer"])
        self.assertEqual(len(self.until(21)), 2)

    def test_the_next_dose_can_be_taken_a_little_early_and_isnt_reminded(self):
        self.add(left=10)
        self.assertEqual([(d["id"], d["can_answer"]) for d in self.today()["next"]], [("1-202612082000", False)])
        self.until(17)
        self.assertTrue(self.today()["next"][0]["can_answer"])
        self.ask(self.phone, "POST", "/doses/1-202612082000/taken", {})
        self.assertEqual(self.today()["next"][0]["id"], "1-202612092000")
        self.assertEqual(self.until(21), [])
        self.assertIn("9 tablets left", self.sade.get(self.list + "/1").text)

    def test_two_doses_close_together_can_both_be_taken_early(self):
        self.add(times=("20:00", "22:00"))
        self.until(19)
        for dose in ("1-202612082000", "1-202612082200"):
            self.assertEqual((self.today()["next"][0]["id"], self.today()["next"][0]["can_answer"]), (dose, True))
            self.assertEqual(self.ask(self.phone, "POST", f"/doses/{dose}/taken", {})[0], 200)
        self.assertEqual(self.until(23), [])

    def test_a_dose_that_isnt_there_cant_be_answered(self):
        self.add()
        for dose in ("1-202612072000", "1-202612092000", "2-202612082000", "x", "1-209912082000"):
            self.assertEqual(self.ask(self.phone, "POST", f"/doses/{dose}/taken", {})[0], 404, dose)

    def test_reminders_dont_use_up_the_days_messages(self):
        for n in range(4):
            self.add(f"M{n}")
        self.assertEqual(len(self.until(21)), 12)
        self.coach.circle(self.circle).data.add("to_do", id="x", title="X", body="X", due_utc="2026-12-08T21:00:00.000Z")
        self.coach.rules = list(engine.RULES)
        self.assertIn("reminder", [n["kind"] for n in self.coach.tick()])

    def test_after_the_server_was_down_a_late_dose_isnt_reminded_nor_missed(self):
        self.add(dont_skip="1")
        self.s.clock.now = self.s.clock.now.replace(hour=22)
        self.assertEqual([n for n in self.coach.tick() if n["kind"] == "medicine"], [])
        self.assertEqual(len(self.today()["doses"]), 1)
        self.assertNotIn("Last 7 days", self.sade.get(self.list).text)

    def test_flying_doesnt_ask_for_the_same_dose_twice(self):
        self.ask(self.phone, "POST", "/samples", {"zone": "Africa/Lagos", "samples": []})
        self.add(times=("17:00",))
        self.assertEqual(len(self.until(16)), 1)
        self.took()
        # 17:00 comes round again in New York, six hours later.
        self.ask(self.phone, "POST", "/samples", {"zone": "America/New_York", "samples": []})
        self.assertEqual(self.until(23), [])
        self.assertEqual(len(self.until(22, days=1)), 1)

    def test_a_flight_east_over_a_doses_time_lists_and_counts_it_but_doesnt_ask_for_it_late(self):
        self.add(left=10)
        self.until(18, days=1)
        self.ask(self.phone, "POST", "/samples", {"zone": "Asia/Kolkata", "samples": []})  # 23:30 there
        self.assertEqual([d["id"] for d in self.today()["doses"]], ["1-202612092000"])
        self.assertEqual(self.until(20), [])
        self.assertIn("8 tablets left", self.sade.get(self.list + "/1").text)

    def test_the_phone_gets_which_dose_it_is_on_the_stream(self):
        self.add()
        self.until(20)
        with Stream(self.s, self.phone) as stream:
            (message,) = [m for m in stream.backlog() if m["kind"] == "medicine"]
        self.assertEqual(message["dose"], "1-202612082000")


class LeftTests(Medicines):
    def refills(self):
        """The refill to-dos on the owner's Home, and what Tayo is told."""
        self.coach.tick()
        listed = [r["title"] for r in self.ask(self.phone, "GET", "/reminders")[1]["reminders"] if r["id"].startswith("refill-")]
        told = re.findall(r"Grandma’s Amlodipine 5 mg [^.]*\.", self.tayo.get("/").text)
        return listed, told

    def left(self):
        return self.sade.get(self.list + "/1").find(r"([\d.]+) tablets? left")

    def test_one_comes_off_for_every_dose_due_taken_or_not(self):
        self.add(left=10)
        self.until(20)
        self.took()
        self.until(21, days=2)
        self.assertEqual(self.left(), "7")

    def test_buying_adds_and_counting_replaces(self):
        at = self.add(left=10)
        self.until(21)
        self.sade.post(f"{at}/bought", amount="60")
        self.assertEqual(self.left(), "69")
        self.folake.post(f"{at}/count", amount="50")
        self.assertEqual(self.left(), "50")
        self.assertEqual(self.sade.post(f"{at}/bought", amount="lots").status, 400)

    def test_the_owner_and_caregivers_hear_at_7_days_3_and_1_and_the_first_asks_for_a_count(self):
        self.add(left=9)
        self.assertEqual(self.refills(), ([], []))
        self.until(21, days=1)
        self.assertEqual(self.refills(), (["Amlodipine runs out in about 7 days"], ["Grandma’s Amlodipine 5 mg runs out in about 7 days."]))
        body = lambda: self.ask(self.phone, "GET", "/reminders")[1]["reminders"][0]["body"]
        self.assertIn("Count what’s left", body())
        self.until(21, days=3)
        self.assertEqual(self.refills()[0], ["Amlodipine runs out in about 7 days"])
        self.until(21, days=1)
        self.assertEqual(self.refills(), (["Amlodipine runs out in about 3 days"], ["Grandma’s Amlodipine 5 mg runs out in about 3 days."]))
        self.assertIn("Time to buy more", body())
        self.until(21, days=2)
        self.assertEqual(self.refills()[0], ["Amlodipine runs out in about 1 day"])

    def test_buying_more_ends_the_notice_and_the_next_one_starts_at_the_first_again(self):
        at = self.add(left=2)
        self.assertEqual(self.refills()[0], ["Amlodipine runs out in about 2 days"])
        self.sade.post(f"{at}/bought", amount="6")
        self.assertEqual(self.refills(), ([], []))
        self.until(21)
        self.assertEqual(self.refills()[0], ["Amlodipine runs out in about 7 days"])

    def test_the_first_notice_is_as_early_as_the_medicine_says(self):
        at = self.add(left=12)
        self.sade.post(f"{at}/refill", days="14")
        self.assertEqual(self.refills()[0], ["Amlodipine runs out in about 12 days"])
        self.assertEqual(self.sade.post(f"{at}/refill", days="0").status, 400)

    def test_pausing_stops_the_reminders_and_the_count_until_it_goes_on(self):
        at = self.add(left=9)
        self.sade.post(f"{at}/pause", on="1")
        self.assertEqual(self.until(21, days=5), [])
        self.assertEqual((self.left(), self.refills()), ("9", ([], [])))
        self.assertEqual(self.today()["next"], [])
        self.sade.post(f"{at}/pause", on="0")
        self.assertEqual(self.until(22), [])
        self.assertEqual(len(self.until(21, days=1)), 3)
        self.assertEqual(self.left(), "8")

    def test_a_weekly_medicine_lasts_weeks(self):
        at = self.add(days="4", left=4)
        self.assertIn("About 30 days left", self.sade.get(at).text)
        self.assertEqual(self.refills()[0], [])
        # One left, for Thursday: the notices follow the days, not the doses.
        self.sade.post(f"{at}/count", amount="1")
        seen = []
        for _ in range(11):
            self.until(22, days=0 if self.s.clock.now.hour < 22 else 1)
            seen += [t for t in self.refills()[0] if t not in seen]
        self.assertEqual(seen, ["Amlodipine runs out in about 7 days", "Amlodipine may have run out"])

    def test_without_a_count_nobody_is_warned(self):
        self.add()
        self.until(21, days=3)
        self.assertEqual(self.refills(), ([], []))
        self.assertIn("Add how many there are", self.sade.get(self.list).text)

    def test_taking_it_off_the_list_ends_all_of_it(self):
        at = self.add(left=2)
        self.refills()
        self.assertIn(("x", "Take it off the list"), self.sade.get(at).buttons)
        asked = self.sade.get(f"{at}/remove")
        self.assertIn("Ask a doctor before stopping a medicine", asked.text)
        self.assertEqual(asked.buttons, [("xx", "Take it off the list"), ("o", "Keep it")])
        self.sade.post(f"{at}/remove")
        self.assertEqual((self.refills(), self.until(21), self.today()["medicines"]), (([], []), [], []))


if __name__ == "__main__":
    import unittest
    unittest.main()
