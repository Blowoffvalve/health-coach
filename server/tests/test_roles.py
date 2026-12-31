"""Who may do what in a circle: every role against every route (#69)."""
import sqlite3
import unittest
from datetime import datetime, timedelta, timezone

from coach.server import ROUTES
from tests.harness import Server, Stream, steps
from tests.test_circles import READS, WRITES, ZONE, CircleApi, fill

NOW = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)

# Written out rather than read from ROUTES, so a route's permission can't change without a test saying so.
SEES_SETUP = {("GET", "/setup")}
VIEWS = {("GET", route) for route in READS} - SEES_SETUP - {("GET", "/notifications"), ("GET", "/bugs"), ("GET", "/consent"),
                                                              ("GET", "/phone/move"), ("GET", "/blood-pressure/say")}
CHANGES = {("PUT", route) for route in ("/profile", "/settings/budget", "/settings/meal-windows",
                                        "/settings/walk-times", "/settings/sleep", "/settings/modules", "/settings/home")}
EVERYTHING = {("GET", route) for route in READS} | set(WRITES)
# An alert is about the owner, not for them.
CARES = {("POST", "/alerts/<id>/answer")}
# A person's roles in the circle -> the routes they can use there, and the answer to the others.
ALLOWED = {
    "owner": (EVERYTHING - CARES, 403),
    "primary caregiver": (SEES_SETUP | VIEWS | CHANGES | CARES, 403),
    "caregiver": (SEES_SETUP | VIEWS | CARES, 403),
    "caregiver who owns another circle": (SEES_SETUP | VIEWS | CARES, 403),
    "admin and caregiver": (SEES_SETUP | VIEWS | CARES, 403),
    "admin": (SEES_SETUP, 403),
    "admin with a circle, read-only token": (set(), 404),
    "caregiver not allowed yet": (set(), 404),
    "primary caregiver whose place ended": (set(), 404),
    "owner of another circle": (set(), 404),
    "nobody's": (set(), 404),
}
# A request each route answers with 200, for someone who may make it.
GOOD = {**{("GET", route): (path, None) for route, path in READS.items()},
        **{route: (path, body) for route, (path, body, _) in WRITES.items()},
        ("POST", "/meals"): ("/meals", {"id": "another", "caption": "rice"}),
        ("POST", "/reminders/<id>/done"): ("/reminders/look/done", {}), ("POST", "/caregivers/<id>/stop"): ("/caregivers/<stopped>/stop", {}),
        ("POST", "/doses/<id>/taken"): ("/doses/1-202612081400/taken", {}), ("POST", "/doses/<id>/undo"): ("/doses/1-202612081400/undo", {}),
        ("POST", "/alerts/<id>/answer"): ("/alerts/1/answer", {"answer": "check"})}
# Last, as the others need the meal, and coach to be on.
ORDER = sorted(GOOD, key=lambda route: (route[1] == "/turn-off", route[0] == "DELETE"))


class Circle(unittest.TestCase):
    def setUp(self):
        self.s = self.enterContext(Server(start=NOW, rules=[]))
        self.coach = self.s.coach
        # Not the first circle: its owner is the admin.
        self.circle = self.coach.new_circle("Folake")
        self.owner = self.owner_of(self.circle)

    def owner_of(self, circle=None):
        return self.coach.circle(circle).data.owner_id

    def caregiver(self, person=None, allowed=True, **place):
        person = person or self.coach.new_person("zz-account")
        self.coach.add_caregiver(self.circle, person, "zz-alias", **place)
        if allowed:
            self.coach.allow_caregiver(self.circle, person)
        return person

    def token(self, person, **kind):
        status, body = self.s.call("POST", "/pair", {"code": self.coach.new_pairing_code(person=person, **kind)})
        self.assertEqual(status, 200, body)
        return body["token"]

    def ask(self, token, method, path, body=None):
        return self.s.call(method, f"/circles/{self.circle}{path}", body, token=token)

    def dump(self):
        db = sqlite3.connect(self.s.path)
        try:
            return list(db.iterdump())
        finally:
            db.close()


class EveryRoleTests(Circle):
    def setUp(self):
        super().setUp()
        fill(CircleApi(self, self.s, self.circle))
        self.coach.circle(self.circle).data.add("alert", id=1, opened_at="2026-12-08T14:00:00.000Z")
        self.coach.circle(self.circle).data.add("to_do", id="look", title="Look", body="Look", due_utc="2026-12-01T00:00:00.000Z")
        admin_too = self.coach.new_person("zz-account", admin=True)
        ended = self.caregiver(primary=True)
        with self.coach.store.transaction() as db:
            db.execute("UPDATE membership SET ended_at = ?, ended_by = ? WHERE person_id = ?",
                       ("2026-12-08T14:00:00.000Z", self.owner, ended))
        self.stopped = self.caregiver()
        self.tokens = {
            "primary caregiver": self.token(self.caregiver(primary=True)),
            "caregiver": self.token(self.caregiver()),
            "caregiver who owns another circle": self.token(self.caregiver(self.owner_of(self.coach.new_circle()))),
            "admin and caregiver": self.token(self.caregiver(admin_too)),
            "admin": self.token(self.coach.new_person("zz-account", admin=True)),
            # A caregiver here as well, to show that it stays in its own circle even so.
            "admin with a circle, read-only token": self.token(self.caregiver(self.owner_of()), read_only=True),
            "caregiver not allowed yet": self.token(self.caregiver(allowed=False, primary=True)),
            "primary caregiver whose place ended": self.token(ended),
            "owner of another circle": self.token(self.owner_of(self.coach.new_circle())),
            "nobody's": self.token(self.coach.new_person("zz-account")),
            "owner": self.token(self.owner),
        }

    def test_every_route_and_role_is_here(self):
        self.assertEqual({(method, path) for method, path, *_ in ROUTES}, EVERYTHING)
        self.assertEqual(set(self.tokens), set(ALLOWED))

    def test_each_role_can_use_its_routes_and_no_others(self):
        # The owner goes last: they delete the meal.
        for role, token in self.tokens.items():
            allowed, refusal = ALLOWED[role]
            for method, route in ORDER:
                path, body = GOOD[method, route]
                path = path.replace("<stopped>", str(self.stopped))
                with self.subTest(f"{role}: {method} {route}"):
                    if (method, route) in allowed:
                        status, answer = self.ask(token, method, path, body)
                        self.assertEqual(status, 200, answer)
                        self.assertNotIn("zz-account", repr(answer))
                        continue
                    before = self.dump()
                    status, answer = self.ask(token, method, path, body)
                    wrong_kind = role.endswith("read-only token") and method != "GET"
                    self.assertEqual(status, 403 if wrong_kind else refusal, answer)
                    self.assertEqual(list(answer), ["error"])
                    self.assertEqual(self.dump(), before)

    def test_nobody_gets_the_owners_stream(self):
        for role, token in self.tokens.items():
            with self.subTest(role):
                self.assertEqual(self.ask(token, "GET", "/events")[0], 404)
        for role in ("primary caregiver", "caregiver", "admin", "nobody's"):
            with self.subTest(role), Stream(self.s, self.tokens[role]) as stream:
                self.assertEqual(stream.status, 404)

    def test_setup_says_nothing_about_health(self):
        self.assertEqual(self.ask(self.tokens["admin"], "GET", "/setup")[1],
                         {"last_upload": "2026-12-08T15:00:00.000Z", "phone_paired": "2026-12-08T15:00:00.000Z", "app": None})


class OwnerAndCaregiverTests(Circle):
    def test_one_phone_shows_both_circles_with_each_ones_rights(self):
        own = self.coach.new_circle("Bola")
        both = self.token(self.caregiver(self.owner_of(own)))
        self.s.call("POST", "/samples", {"samples": [steps("a", NOW - timedelta(hours=1), 1111)]}, token=self.token(self.owner))
        self.assertEqual(self.s.call("POST", "/samples", {"samples": [steps("a", NOW - timedelta(hours=1), 2222)]}, token=both)[0], 200)
        self.assertEqual(self.ask(both, "GET", "/today")[1]["steps"], 1111)
        self.assertEqual(self.s.call("GET", "/today", token=both)[1]["steps"], 2222)
        self.assertEqual(self.s.call("GET", f"/circles/{own}/today", token=both)[1]["steps"], 2222)
        self.assertEqual(self.s.call("PUT", "/settings/walk-times", {"times": ["12:00"]}, token=both)[0], 200)
        self.assertEqual(self.ask(both, "PUT", "/settings/walk-times", {"times": ["12:00"]})[0], 403)

    def test_without_a_circle_of_their_own_a_person_has_to_name_one(self):
        token = self.token(self.caregiver())
        self.assertEqual(self.s.call("GET", "/today", token=token), (404, {"error": "you have no circle of your own"}))
        self.assertEqual(self.ask(token, "GET", "/today")[0], 200)

    def test_a_circle_that_isnt_there_looks_like_one_that_isnt_theirs(self):
        token = self.token(self.coach.new_person("zz-account"))
        self.assertEqual(self.s.call("GET", "/circles/999/today", token=token), self.ask(token, "GET", "/today"))
        self.assertEqual(self.s.call("GET", "/circles/" + "9" * 40 + "/today", token=token)[0], 404)

    def test_a_primary_caregivers_phone_doesnt_move_the_owner_to_its_time_zone(self):
        self.s.call("POST", "/samples", {"zone": ZONE, "samples": []}, token=self.token(self.owner))
        caregiver = self.token(self.caregiver(primary=True))
        for path, body in (("walk-times", {"times": ["12:00"]}), ("meal-windows", {"windows": []})):
            self.assertEqual(self.ask(caregiver, "PUT", f"/settings/{path}", {**body, "zone": "Asia/Tokyo"})[0], 200)
        self.assertEqual(self.ask(caregiver, "GET", "/today")[1]["zone"], ZONE)

    def test_an_owner_cant_be_their_own_caregiver(self):
        with self.assertRaises(ValueError):
            self.caregiver(self.owner)


class NameTests(Circle):
    def test_a_caregiver_reads_their_own_name_for_the_owner_or_the_owners(self):
        named, unnamed = self.caregiver(owner_alias="Mum"), self.caregiver()
        self.assertEqual([self.coach.store.owner_name(self.circle, p) for p in (named, unnamed, self.owner)],
                         ["Mum", "Folake", "Folake"])


class PhoneTests(Circle):
    def test_pairing_a_new_phone_unpairs_the_old_one(self):
        old, new = self.token(self.owner), self.token(self.owner)
        self.assertEqual(self.s.call("GET", "/today", token=old)[0], 401)
        self.assertEqual(self.s.call("POST", "/samples", {"samples": []}, token=old)[0], 401)
        self.assertEqual(self.s.call("GET", "/today", token=new)[0], 200)

    def test_the_old_phones_open_stream_ends(self):
        with Stream(self.s, self.token(self.owner)) as old:
            old.backlog()
            new = self.token(self.owner)
            self.s.call("POST", "/notifications/test", {}, token=new)
            with self.assertRaises(EOFError):
                old.message()

    def test_a_phone_unpaired_during_its_replay_gets_no_more_of_it(self):
        old = self.token(self.owner)
        for _ in range(3):
            self.s.call("POST", "/notifications/test", {}, token=old)
        replay = self.coach.events({"Authorization": f"Bearer {old}"})
        self.assertIn(b"Test from the coach", next(replay))
        self.token(self.owner)
        self.assertEqual(list(replay), [])

    def test_other_peoples_phones_and_read_only_tokens_stay_paired(self):
        admin = self.owner_of()
        phone, reader, other = self.token(admin), self.token(admin, read_only=True), self.token(self.owner)
        self.token(admin, read_only=True)
        self.assertEqual([self.s.call("GET", "/today", token=t)[0] for t in (phone, reader, other)], [200] * 3)
        self.token(admin)
        self.assertEqual([self.s.call("GET", "/today", token=t)[0] for t in (phone, reader, other)], [401, 200, 200])

    def test_the_database_refuses_a_second_phone(self):
        self.token(self.owner)
        with self.assertRaises(sqlite3.IntegrityError), self.coach.store.transaction() as db:
            db.execute("INSERT INTO phone (person_id, token_hash, paired_at) VALUES (?, 'x', '2026-12-08T15:00:00.000Z')",
                       (self.owner,))

    def test_only_the_admin_gets_a_read_only_token(self):
        for person in (self.owner, self.caregiver(), self.coach.new_person("zz-account", admin=True)):
            with self.assertRaises(ValueError):
                self.coach.new_pairing_code(read_only=True, person=person)


if __name__ == "__main__":
    unittest.main()
