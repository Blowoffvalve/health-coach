"""Turning off coach: what stops, who is told, turning it back on, and the deletion after 30 days (#76)."""
import re
import sqlite3
from datetime import timedelta

from coach import schema, totp
from coach.store import LEFT
from tests.harness import Browser, Stream, sample, steps
from tests.test_missed_doses import Missed


class Off(Missed):
    """Folake's circle, as in `Missed`: Sade can change things, Tayo and Femi can see, and Femi has a circle of his own."""

    def own(self, method, path, body=None, token=None):
        """The owner's app asks."""
        return self.s.call(method, path, body, token=token or self.phone)

    def turn(self, on):
        status, body = self.own("POST", "/turn-on" if on else "/turn-off", {})
        self.assertEqual(status, 200, body)
        return body

    def days(self, n):
        self.s.clock.advance(days=n)
        self.coach.tick()

    def rows(self, sql, *args):
        db = sqlite3.connect(self.s.path)
        try:
            return db.execute(sql, args).fetchall()
        finally:
            db.close()


class StoppingTests(Off):
    def test_the_app_is_told_the_day_the_data_goes_and_turning_off_twice_changes_nothing(self):
        self.assertIsNone(self.own("GET", "/consent")[1]["turned_off"])
        self.assertEqual(self.turn(False)["turned_off"], {"deleted_on": "2027-01-07"})
        self.s.clock.advance(days=2)
        self.assertEqual(self.turn(False)["turned_off"], {"deleted_on": "2027-01-07"})
        self.assertEqual(self.own("GET", "/consent")[1]["turned_off"], {"deleted_on": "2027-01-07"})
        self.assertEqual(self.rows("SELECT COUNT(*) FROM time_off"), [(1,)])

    def test_nothing_is_taken_read_or_reminded_of(self):
        self.add()
        self.turn(False)
        before = self.rows("SELECT * FROM health_record")
        now = self.s.clock.now
        for method, path, body in (("POST", "/samples", {"samples": [steps("a", now - timedelta(hours=1), 100)]}), ("GET", "/today", None),
                                   ("POST", "/weights", {"id": "w", "weight_kg": 70}), ("GET", "/medicines", None), ("POST", "/notifications/test", {})):
            with self.subTest(path):
                self.assertEqual(self.own(method, path, body), (428, {"error": "coach is turned off"}))
        self.assertEqual(self.rows("SELECT * FROM health_record"), before)
        self.assertEqual(self.until(23, days=2), [])

    def test_a_meal_being_estimated_as_it_is_turned_off_isnt_stored(self):
        self.s.model.during = lambda: self.turn(False)
        self.assertEqual(self.own("POST", "/meals", {"id": "m", "caption": "rice", "zone": "UTC"})[0], 428)
        self.assertEqual(self.rows("SELECT * FROM meal"), [])

    def test_agreeing_again_doesnt_turn_it_on(self):
        self.turn(False)
        answers = [{"about": q["about"], "agreed": True, "version": q["version"]} for q in self.own("GET", "/consent")[1]["questions"]]
        self.assertEqual(self.own("POST", "/consent", {"answers": answers, "present": "Sade", "people": []})[0], 409)
        self.assertIsNotNone(self.own("GET", "/consent")[1]["turned_off"])

    def test_no_caregiver_can_open_anything(self):
        token = self.token(self.sade_id)
        self.assertEqual(self.sade.get(self.at).status, 200)
        self.turn(False)
        for who in (self.sade, self.tayo, self.femi):
            for path in (self.at, f"{self.at}/medicines", f"{self.at}/copy", f"{self.at}/leave"):
                self.assertEqual(who.get(path).status, 404, path)
        self.assertEqual(self.sade.post(f"{self.at}/copy/files").status, 404)
        self.assertEqual(self.ask(token, "GET", "/today")[0], 404)
        self.assertNotIn(self.at, self.sade.get("/").html)

    def test_only_the_owner_can_do_it(self):
        for who in (self.sade_id, self.tayo_id):
            for path in ("/turn-off", "/turn-on", "/days-off"):
                self.assertEqual(self.ask(self.token(who), "POST", path, {"add": True})[0], 403)

    def test_an_invitation_nobody_used_stops_working_also_after_turning_it_on(self):
        secret = self.coach.access.invite(self.circle, "Bisi", False)
        self.turn(False)
        self.assertEqual(Browser(self.s).get(f"/join/{secret}").status, 410)
        self.turn(True)
        self.assertEqual(Browser(self.s).get(f"/join/{secret}").status, 410)

    def test_a_message_the_phone_hasnt_had_yet_isnt_sent_any_more(self):
        self.own("POST", "/notifications/test", {})
        self.turn(False)
        with Stream(self.s, self.phone) as stream:
            self.assertEqual(stream.backlog(), [])

    def test_an_open_alert_ends(self):
        self.miss_two()
        self.turn(False)
        self.assertNotIn("reminders", self.told("sade"))
        self.turn(True)
        self.assertIn("No alerts about", self.page("sade"))


class ToldTests(Off):
    def test_every_caregiver_gets_a_message_and_reads_why_on_their_page(self):
        self.turn(False)
        self.assertEqual(self.pushed(), ["femi", "sade", "tayo"])
        self.assertIn("Grandma has turned off coach. You no longer see Grandma’s health data, and you won’t be told about missed medicines.",
                      self.told("tayo"))
        self.assertEqual(self.pushed(), [])
        self.turn(True)
        self.assertEqual(self.pushed(), ["femi", "sade", "tayo"])
        self.assertIn("Grandma has turned coach back on", self.told("tayo"))
        self.assertEqual(self.tayo.get(self.at).status, 200)

    def test_someone_who_isnt_let_in_yet_isnt_told(self):
        bisi = self.caregiver(allowed=False)
        self.turn(False)
        self.assertEqual(self.coach.store.notices(bisi, self.s.clock.now), [])

    def test_a_message_waits_for_quiet_hours_to_end(self):
        self.tayo.post("/preferences", quiet_start="14:00", quiet_end="18:00", cadence="daily", voice="0", zone="UTC")
        self.turn(False)
        self.assertEqual(self.pushed(), ["femi", "sade"])
        self.s.clock.advance(hours=4)
        self.assertEqual(self.pushed(), ["tayo"])

    def test_a_caregiver_with_an_app_and_the_admin_are_told_in_it(self):
        self.turn(False)
        titles = lambda circle: [r["title"] for r in self.s.call("GET", "/reminders", token=self.s.pair(circle))[1]["reminders"]]
        self.assertIn("Aunty has turned off coach", titles(self.femi_circle))
        account = self.coach.store.account_name(self.owner)
        self.assertIn(f"{account} has turned off coach", titles(1))

    def test_an_owner_who_cares_for_someone_still_hears_of_their_alerts(self):
        self.s.call("POST", "/turn-off", {}, token=self.femi_phone)
        self.add()
        self.pushes(22, days=1)
        with Stream(self.s, self.femi_phone) as stream:
            self.assertEqual([m["kind"] for m in stream.backlog()], ["alert"])


class BackOnTests(Off):
    def test_everything_is_as_it_was(self):
        self.add(left=30)
        self.own("POST", "/samples", {"samples": [steps("a", self.s.clock.now - timedelta(hours=1), 100)]})
        kept = [t for t in schema.TABLES if t not in ("time_off", "consent", "notification", "to_do", "medicine", "web_session", "one_time_code")]
        dump = lambda: {t: self.rows(f"SELECT * FROM {t} ORDER BY rowid") for t in kept}
        before = dump()
        self.turn(False)
        self.days(29)
        state = self.turn(True)
        self.assertIsNone(state["turned_off"])
        self.assertEqual(dump(), before)
        self.assertEqual(self.own("GET", "/today")[0], 200)
        [(version, present)] = self.rows("SELECT text_version, who_was_present FROM consent WHERE circle_id = ? AND asked_about ="
                                         " 'cloud_and_circle' ORDER BY id DESC LIMIT 1", self.circle)
        self.assertEqual((version, present), self.rows("SELECT text_version, who_was_present FROM consent WHERE circle_id = ? AND asked_about ="
                                                       " 'cloud_and_circle' ORDER BY id LIMIT 1", self.circle)[0])

    def test_reminders_start_at_once_and_the_doses_in_between_arent_missed(self):
        self.add(left=30)
        self.turn(False)
        self.days(5)
        self.turn(True)
        self.assertEqual([n["title"] for n in self.until(20, 5)], ["Time for Amlodipine"])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM dose WHERE circle_id = ?", self.circle), [(1,)])

    def test_a_dose_asked_about_when_it_was_turned_off_isnt_missed_later(self):
        self.add()
        self.until(20, 5)
        self.turn(False)
        self.days(3)
        self.turn(True)
        self.until(12, days=1)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM alert WHERE circle_id = ?", self.circle), [(0,)])

    def sent(self, *records):
        self.assertEqual(self.own("POST", "/samples", {"samples": list(records)})[0], 200)
        return {key for (key,) in self.rows("SELECT key FROM health_record WHERE circle_id = ?", self.circle)}

    def off_for_five_days(self):
        self.turn(False)
        off = self.s.clock.now
        self.days(5)
        state = self.turn(True)
        self.assertEqual(state["days_off"], {"from": off.isoformat(), "minutes": 5 * 24 * 60})
        self.s.clock.advance(hours=2)
        on = off + timedelta(days=5)
        return [steps("before", off - timedelta(minutes=15), 1), steps("into", off - timedelta(minutes=5), 1),
                steps("during", off + timedelta(days=2), 1), steps("out of", on - timedelta(minutes=5), 1), steps("after", on, 1),
                sample("blood_glucose", "reading", off + timedelta(days=1), mg_dl=100)]

    def test_nothing_from_the_days_off_is_stored_until_the_owner_says_so(self):
        records = self.off_for_five_days()
        self.assertEqual(self.sent(*records), {"before", "after"})
        status, state = self.own("POST", "/days-off", {"add": True})
        self.assertEqual((status, state["days_off"]), (200, None))
        self.assertEqual(self.sent(*records), {"before", "into", "during", "out of", "after", "reading"})

    def test_a_no_is_for_good(self):
        records = self.off_for_five_days()
        self.own("POST", "/days-off", {"add": False})
        self.own("POST", "/days-off", {"add": True})
        self.assertEqual(self.sent(*records), {"before", "after"})
        self.assertEqual(self.own("POST", "/days-off", {"add": "yes"})[0], 400)

    def test_what_is_left_is_asked_again_and_the_count_is_marked_until_then(self):
        at = self.add(left=30)
        self.add("Metformin", left=60)
        self.add("Lisinopril")
        self.assertFalse(self.own("GET", "/consent")[1]["recount"])
        self.turn(False)
        self.days(5)
        self.assertTrue(self.turn(True)["recount"])
        self.assertIn("Count what’s left: coach was off for a while", self.sade.get(self.list).text)
        page = self.sade.get(f"{self.list}/recount")
        self.assertIn("Amlodipine 5 mg, tablets left", page.text)
        self.assertNotIn("Lisinopril", page.text)
        names = {name: page.find(rf'>{name} 5 mg, tablets left<input type="text" name="(left\d+)"') for name in ("Amlodipine", "Metformin")}
        self.assertEqual(self.sade.post(f"{self.list}/recount", **{names["Amlodipine"]: "lots"}).status, 400)
        # One of them now, the other later.
        self.sade.post(f"{self.list}/recount", **{names["Amlodipine"]: "21", names["Metformin"]: ""})
        self.assertIn("21 tablets left", self.sade.get(at).text)
        self.assertTrue(self.own("GET", "/consent")[1]["recount"])
        self.sade.post(f"{self.list}/recount", **{names["Metformin"]: "50"})
        self.assertFalse(self.own("GET", "/consent")[1]["recount"])


class DeletionTests(Off):
    def fill(self):
        """Something in every table of the circle, and the owner's own words where they can be."""
        self.miss_two()
        self.add("qq-pill", left=30)
        self.own("POST", "/bugs", {"id": "b", "text": "qq-bug"})
        self.own("POST", "/samples", {"samples": [steps("qq-steps", self.s.clock.now - timedelta(hours=1), 100)]})
        self.own("POST", "/meals", {"id": "m", "caption": "qq-suya", "zone": "UTC"})
        self.coach.circle(self.circle).labs.add(self.sade_id, b"\xff\xd8\xff qq-picture", self.s.clock.now.date())
        with self.coach.store.transaction() as db:
            db.execute("UPDATE circle SET owner_name = 'qq-owner' WHERE id = ?", (self.circle,))
            db.execute("UPDATE person SET account_name = 'qq-account' WHERE id = ?", (self.owner,))

    def in_file(self):
        """Which of the owner's words can be read in the database file or its log."""
        files = [p for p in self.s.path.parent.glob("coach.db*") if ".before-" not in p.name]
        return {(p.name, w) for p in files for w in re.findall(rb"qq-[a-z]+", p.read_bytes())}

    def others(self):
        """What the tables hold of everyone else."""
        tables = {t: c for t, c in schema.SCOPE.items() if c == "circle_id"}
        return {t: self.rows(f"SELECT * FROM {t} WHERE circle_id <> ? AND NOT ('{t}' IN ('to_do', 'notification'))", self.circle) for t in tables}

    def test_after_30_days_nothing_of_the_circle_is_left_and_the_others_are_unchanged(self):
        self.fill()
        self.turn(False)
        self.coach.tick()
        self.assertTrue(self.in_file())
        before = self.others()
        self.s.clock.advance(days=29, hours=23)
        self.coach.tick()
        self.assertEqual(len(self.rows("SELECT 1 FROM circle WHERE id = ?", self.circle)), 1)
        self.s.clock.advance(hours=2)
        self.coach.tick()
        for table, column in schema.SCOPE.items():
            with self.subTest(table):
                self.assertEqual(self.rows(f"SELECT * FROM {table} WHERE {column} = ?", self.circle if column == "circle_id" else self.owner), [])
        self.assertEqual(self.rows("SELECT * FROM person WHERE id = ?", self.owner), [])
        self.assertEqual(self.rows("PRAGMA foreign_key_check"), [])
        self.assertFalse(self.in_file())
        self.assertEqual(self.others(), before)
        self.assertEqual(self.own("GET", "/consent")[0], 401)

    def test_the_admin_page_says_that_a_circle_was_deleted_but_not_whose(self):
        page = self.admin_page()
        name = "Qq Ajayi"
        with self.coach.store.transaction() as db:
            db.execute("UPDATE person SET account_name = ? WHERE id = ?", (name, self.owner))
        self.assertIn(name, page.get("/admin").text)
        self.turn(False)
        self.assertIn("Turned off by the owner. Deleted on 7 January 2027", page.get("/admin").text)
        here = f"/admin/circles/{self.circle}"
        self.assertNotIn("Features", page.get(here).text)
        self.assertEqual([page.post(f"{here}/{what}", **form).status for what, form in (
            ("features", {"module": "walk", "on": "1"}), ("home", {"home": "full"}), ("add", {"account": "New", "name": "New"}))], [409] * 3)
        for _ in range(3):
            self.days(10)
            page = self.admin_page()
        said = page.get("/admin").text
        self.assertIn("A circle was deleted on 7 January 2027", said)
        self.assertNotIn(name, said)

    def admin_page(self):
        page, admin = Browser(self.s), self.coach.store.admin()
        page.post("/in/" + self.coach.new_sign_in_link(admin))
        self.s.clock.advance(minutes=1)
        self.secret = self.coach.store.totp_secret(admin) or totp.new_secret()
        page.post("/admin/code", secret=self.secret, code=totp.code(self.secret, self.s.clock()))
        return page

    def test_a_new_phone_opens_on_turned_off_and_can_turn_it_back_on(self):
        self.turn(False)
        new = self.token(self.owner)
        self.assertIsNotNone(self.own("GET", "/consent", token=new)[1]["turned_off"])
        self.assertIsNone(self.own("POST", "/turn-on", {}, token=new)[1]["turned_off"])

    def test_the_owner_is_told_once_3_days_before_and_nothing_else_is_sent(self):
        self.add()
        self.turn(False)
        self.s.clock.advance(days=26, hours=23)
        self.assertEqual(self.coach.tick(), [])
        self.s.clock.advance(hours=1)
        (told,) = self.coach.tick()
        self.assertEqual((told["kind"], told["title"]), ("deletion", "Your data will be deleted on Thursday"))
        self.assertEqual(self.coach.tick(), [])
        with Stream(self.s, self.phone) as stream:
            (shown,) = stream.backlog()
        self.assertEqual(self.own("POST", "/notifications/delivered", {"id": shown["id"]})[0], 200)

    def test_an_owner_who_cares_for_someone_else_keeps_that(self):
        femi = self.femi
        self.s.call("POST", "/turn-off", {}, token=self.femi_phone)
        for _ in range(3):
            self.days(10)
            femi.get("/")
        self.assertIsNone(self.coach.store.own_circle(self.femi_id))
        self.assertEqual(femi.get(self.at).status, 200)
        self.assertEqual(Browser(self.s).post("/in/" + self.coach.new_sign_in_link(self.femi_id)).status, 200)
        self.assertEqual(self.s.call("GET", "/consent", token=self.femi_phone)[0], 401)

    def test_someone_another_circle_remembers_is_only_nameless_there(self):
        self.coach.access.end(self.circle, self.femi_id, self.owner)
        self.s.call("POST", "/turn-off", {}, token=self.femi_phone)
        self.days(30)
        self.assertEqual(self.coach.store.account_name(self.femi_id), LEFT)
        self.assertNotIn(self.femi_id, dict(self.coach.store.accounts()))
        self.assertEqual(self.rows("PRAGMA foreign_key_check"), [])
        self.assertIsNotNone(self.coach.store.alias(self.circle, self.femi_id))

    def test_a_caregiver_with_no_circle_left_is_signed_out(self):
        self.turn(False)
        self.days(30)
        self.assertEqual(self.rows("SELECT * FROM web_session WHERE person_id IN (?, ?)", self.sade_id, self.tayo_id), [])

    def test_the_next_circle_gets_none_of_it(self):
        self.s.call("POST", "/turn-off", {}, token=self.femi_phone)
        self.days(30)
        again = self.coach.new_circle("Bola", confirmed=True)
        self.assertEqual(again, self.femi_circle)
        self.assertEqual(self.coach.circle(again).data.owner_id, self.coach.store.read("SELECT owner_id FROM circle WHERE id = ?", (again,))[0][0])

    def test_the_admins_own_circle_can_go_too_and_the_server_goes_on(self):
        self.s.call("POST", "/turn-off", {}, token=self.s.pair(1))
        self.days(30)
        self.assertEqual(self.admin_page().get("/admin").status, 200)
        self.s.model.spent = 1000.0
        self.coach.check_spending()
        self.assertEqual(self.s.push.next()[1], "Running costs are at $1000 of $50 this month.")
        self.coach.check_spending()
        self.assertTrue(self.s.push.quiet())
        self.coach.tick()

    def test_a_reader_holding_the_file_only_delays_the_rebuild(self):
        self.fill()
        self.turn(False)
        reader = sqlite3.connect(self.s.path, isolation_level=None)
        reader.execute("BEGIN")
        reader.execute("SELECT * FROM circle").fetchall()
        self.days(30)
        reader.close()
        self.coach.tick()
        self.assertFalse(self.in_file())
