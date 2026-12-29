"""The owner is told, once, when a night's HRV keeps arriving without the sleep it was measured in (#164)."""
import unittest
from datetime import datetime, timedelta, timezone

from tests.harness import FITBIT, Server, Stream, sample, steps

# A Tuesday, 08:00 UTC: the night to it has just arrived.
TUESDAY = datetime(2026, 12, 8, 8, 0, tzinfo=timezone.utc)
ALL = ["steps", "hrv", "sleep"]
DAY = timedelta(days=1)


class MissingSleepTests(unittest.TestCase):
    def setUp(self):
        self.server = Server(start=TUESDAY)
        self.server.__enter__()
        self.addCleanup(self.server.__exit__, None, None, None)
        self.token = self.server.pair()

    def upload(self, *records, follows=ALL):
        payload = {"zone": "UTC", "samples": list(records), **({} if follows is None else {"follows": follows})}
        status, answer = self.server.call("POST", "/samples", payload, token=self.token)
        self.assertEqual(status, 200, answer)
        return answer["sleep_missing"]

    def hrv(self, day=0, source=FITBIT):
        """That of the night to Tuesday, or `day` days later."""
        return sample("hrv", f"hrv{day}", TUESDAY + day * DAY - timedelta(hours=4), source=source, offset=0, rmssd_ms=30.0)

    def sleep(self, day=0, hours=8, source=FITBIT):
        """The night to Tuesday, or `day` days later: until 06:30."""
        end = TUESDAY + day * DAY - timedelta(minutes=90)
        return sample("sleep", f"sleep{day}", end - timedelta(hours=hours), end, source=source, offset=0, stages=[])

    def at(self, day, hour=8, minute=0):
        self.server.clock.now = TUESDAY.replace(hour=hour, minute=minute) + day * DAY

    def told(self, days=20):
        """What the owner was told about sleep that is missing, oldest first."""
        self.server.coach.tick()
        out = []
        for n in range(days):
            day = (TUESDAY + n * DAY).date()
            listed = self.server.call("GET", f"/notifications?zone=UTC&date={day}", token=self.token)[1]["notifications"]
            out += [m for m in listed if m["kind"] == "missing_sleep"]
        return out

    def outage(self, **more):
        """Sleep arrives on Tuesday, and from Wednesday only HRV. Left at Thursday 08:05."""
        self.upload(self.sleep(), self.hrv(), **more)
        self.at(1)
        self.upload(self.hrv(1), **more)
        self.at(2, 8, 5)

    def test_hrv_without_sleep_for_a_day_is_told_with_the_day_and_the_app_to_open(self):
        self.outage()
        [message] = self.told()
        self.assertEqual((message["title"], message["body"], message["screen"]),
                         ("Your sleep hasn't arrived since Tuesday", "Opening Google Health may help.", "google_health"))

    def test_it_ends_once_the_device_has_sent_nothing_for_30_days(self):
        self.outage()
        self.assertEqual(len(self.told()), 1)
        self.at(29)
        self.assertTrue(self.upload())
        self.at(32)
        self.assertFalse(self.upload())

    def test_an_outage_is_told_once_not_once_a_night(self):
        self.outage()
        for day in range(2, 12):
            self.at(day)
            self.upload(self.hrv(day))
            self.at(day, 12)
            self.server.coach.tick()
        self.assertEqual(len(self.told()), 1)

    def test_sleep_that_lands_within_a_day_is_not_missing(self):
        self.upload(self.sleep(), self.hrv())
        self.at(1)
        self.assertTrue(self.upload(self.hrv(1)))
        self.at(2, 7, 55)
        self.assertEqual(self.told(), [])
        self.assertFalse(self.upload(self.sleep(1)))
        self.at(2, 12)
        self.assertEqual(self.told(), [])

    def test_the_day_counts_from_when_the_hrv_arrived_not_from_the_night(self):
        self.upload(self.sleep(), self.hrv())
        self.at(3)  # the phone was off for two days
        self.upload(self.hrv(1), self.hrv(2))
        self.at(3, 20)
        self.assertEqual(self.told(), [])

    def test_a_short_night_covers_its_hrv(self):
        self.upload(self.sleep(), self.hrv())
        self.at(1)
        self.upload(self.hrv(1), self.sleep(1, hours=2.75))
        self.at(3)
        self.assertEqual(self.told(), [])

    def test_a_night_missed_before_sleep_came_back_is_let_go(self):
        self.upload(self.sleep(), self.hrv())
        self.at(1)
        self.upload(self.hrv(1))
        self.at(2, 7)
        self.upload(self.hrv(2), self.sleep(2))
        self.at(4)
        self.assertEqual(self.told(), [])

    def test_a_nap_doesnt_end_the_outage_and_a_night_does(self):
        self.outage()
        self.assertEqual(len(self.told()), 1)
        nap = TUESDAY + 2 * DAY + timedelta(minutes=1)
        self.assertTrue(self.upload(sample("sleep", "nap", nap - timedelta(minutes=50), nap, offset=0, stages=[])))
        self.at(3)
        self.assertFalse(self.upload(self.hrv(3), self.sleep(3)))

    def test_a_later_outage_is_told_again(self):
        self.outage()
        self.told()
        self.at(3)
        self.upload(self.hrv(3), self.sleep(3))
        self.at(4)
        self.upload(self.hrv(4))
        self.at(5, 8, 5)
        self.assertEqual([m["title"] for m in self.told()],
                         ["Your sleep hasn't arrived since Tuesday", "Your sleep hasn't arrived since Friday"])

    def test_more_of_the_last_night_arriving_late_is_no_new_outage(self):
        self.outage()
        self.told()
        longer = {**self.sleep(), "end": "2026-12-08T07:10:00Z"}
        self.assertTrue(self.upload(longer))
        self.at(3)
        self.assertEqual(len(self.told()), 1)

    def test_an_earlier_start_of_the_last_night_is_no_new_outage(self):
        self.outage()
        self.told()
        self.assertTrue(self.upload({**self.sleep(), "start": "2026-12-07T21:40:00Z"}))
        self.at(3)
        self.assertEqual(len(self.told()), 1)

    def test_a_night_that_comes_late_ends_the_outage_and_the_next_missing_one_is_told_of_its_own(self):
        self.outage()
        self.told()
        self.upload(self.hrv(2))
        self.at(2, 20)
        self.assertFalse(self.upload(self.sleep(1)))  # taken down: a night arrived
        self.at(3, 8, 10)
        self.assertEqual([m["title"] for m in self.told()],
                         ["Your sleep hasn't arrived since Tuesday", "Your sleep hasn't arrived since Wednesday"])
        self.assertTrue(self.upload(self.hrv(3)))  # the second one stays

    def test_the_message_stays_while_sleep_stays_away(self):
        self.outage()
        self.told()
        for day in range(3, 45):
            self.at(day)
            self.assertTrue(self.upload(self.hrv(day)))
        with Stream(self.server, self.token) as stream:
            self.assertIn("missing_sleep", [m["kind"] for m in stream.backlog()])

    def test_the_night_coach_was_turned_off_in_isnt_missing(self):
        self.upload(self.sleep(), self.hrv())
        coach = self.server.coach.circle()
        self.at(1, 5)
        coach.turning_off.turn_off()
        self.at(1)
        coach.turning_off.turn_on()
        self.upload(self.hrv(1), self.sleep(1))
        self.at(2, 8, 5)
        self.assertEqual(self.told(), [])

    def test_a_phone_that_connects_after_sleep_is_back_doesnt_get_the_message(self):
        self.outage()
        self.assertEqual(len(self.told()), 1)
        self.at(3)
        with Stream(self.server, self.token) as stream:
            self.assertIn("missing_sleep", [m["kind"] for m in stream.backlog()])
        self.upload(self.hrv(3), self.sleep(3))
        with Stream(self.server, self.token) as stream:
            self.assertNotIn("missing_sleep", [m["kind"] for m in stream.backlog()])

    def test_not_told_when_the_phone_may_not_read_sleep(self):
        self.outage(follows=["steps", "hrv"])
        self.assertEqual(self.told(), [])
        # Allowed now, and its past nights not sent yet: still not known to be missing.
        self.upload(steps("s", TUESDAY + 2 * DAY, 10), follows=["steps"])
        self.assertEqual(self.told(), [])

    def test_not_told_when_an_older_app_doesnt_say_what_it_reads(self):
        self.outage(follows=None)
        self.assertEqual(self.told(), [])

    def test_after_a_restart_it_waits_until_the_phone_says_what_it_reads(self):
        self.outage()
        self.server.coach.circle().missing_sleep.follows(None)
        self.assertEqual(self.told(), [])
        self.upload(steps("s", TUESDAY + 2 * DAY, 10))
        self.assertEqual(len(self.told()), 1)

    def test_another_devices_hrv_expects_nothing(self):
        self.upload(self.sleep(), self.hrv())
        self.at(1)
        self.upload(self.hrv(1, source="com.sec.android.app.shealth"))
        self.at(3)
        self.assertEqual(self.told(), [])

    def test_sleep_from_another_app_is_sleep(self):
        self.upload(self.sleep(), self.hrv())
        self.at(1)
        self.upload(self.hrv(1), self.sleep(1, source="com.sec.android.app.shealth"))
        self.at(3)
        self.assertEqual(self.told(), [])

    def test_it_waits_for_quiet_hours_to_end(self):
        self.server.call("PUT", "/settings/sleep", {"bedtime": "23:00", "wake": "07:00"}, token=self.token)
        with self.server.coach.store.transaction() as db:
            db.execute("UPDATE person SET quiet_start = '21:00', quiet_end = '10:00', time_zone = 'UTC'")
        self.outage()
        self.assertEqual(self.told(), [])
        self.at(2, 10)
        self.assertEqual(len(self.told()), 1)

    def test_it_waits_while_they_are_asleep(self):
        self.server.call("PUT", "/settings/sleep", {"bedtime": "23:00", "wake": "10:00"}, token=self.token)
        self.outage()
        self.assertEqual(self.told(), [])
        self.at(2, 10, 1)
        self.assertEqual(len(self.told()), 1)

    def test_it_counts_towards_the_daily_cap(self):
        self.outage()
        now = (TUESDAY + 2 * DAY).isoformat()
        with self.server.coach.store.transaction() as db:
            db.executemany("INSERT INTO notification (circle_id, recipient_id, status, kind, key, title, body, screen, created_utc, local_date,"
                           " expires_utc) VALUES (1, 1, 'sent', 'reminder', ?, 't', 'b', 'home', ?, '2026-12-10', ?)",
                           [(f"r{n}", now, now) for n in range(10)])
        self.assertEqual(self.told(), [])
        self.at(3)
        self.assertEqual(len(self.told()), 1)

    def test_long_ago_is_a_date_and_never_says_no_day(self):
        self.upload(self.sleep(), self.hrv())
        self.at(9)
        self.upload(self.hrv(9))
        self.at(10, 8, 5)
        self.assertEqual([m["title"] for m in self.told()], ["Your sleep hasn't arrived since 8 December"])

    def test_someone_whose_sleep_never_came(self):
        self.upload(self.hrv())
        self.at(1, 8, 5)
        self.assertEqual([m["title"] for m in self.told()], ["Your sleep isn't arriving"])

    def test_the_night_coach_was_turned_back_on_in_isnt_missing(self):
        # Records that reach into the time off are left out, so that night has its HRV and not its sleep.
        self.upload(self.sleep(), self.hrv())
        coach = self.server.coach.circle()
        self.at(0, 12)
        coach.turning_off.turn_off()
        self.at(1, 3)
        coach.turning_off.turn_on()
        self.at(1)
        self.upload(self.hrv(1), self.sleep(1))
        self.at(2, 8, 5)
        self.assertEqual(self.told(), [])

    def test_nobody_else_is_told(self):
        coach = self.server.coach
        sade = coach.new_person("Sade")
        coach.add_caregiver(1, sade, "Sade", primary=True)
        coach.store.allow(1, sade, self.server.clock())
        self.outage()
        self.assertEqual(len(self.told()), 1)
        with coach.store.transaction() as db:
            people = {p for (p,) in db.execute("SELECT recipient_id FROM notification WHERE kind = 'missing_sleep'")}
        self.assertEqual(people, {1})


if __name__ == "__main__":
    unittest.main()
