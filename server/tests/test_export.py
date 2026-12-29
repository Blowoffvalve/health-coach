"""Saving a copy: the page to print, the spreadsheet files, who can, and what the owner is told (#76)."""
import csv
import io
import zipfile
from datetime import timedelta

from coach import schema
from coach.export import LEFT_OUT, Export
from tests.harness import LINGO, sample, steps
from tests.test_medicines import Medicines

JPEG = b"\xff\xd8\xff\xe0 a lab report"


class Copies(Medicines):
    def setUp(self):
        super().setUp()
        self.copy = f"{self.at}/copy"
        self.data = self.coach.circle(self.circle)
        self.own = lambda method, path, body=None: self.s.call(method, path, body, token=self.phone)

    def fill(self):
        now = self.s.clock.now
        self.add(left=30)
        records = [steps("old", now - timedelta(days=200), 4321), steps("new", now - timedelta(days=1), 2000),
                   steps("same", now - timedelta(days=1), 1500, source="other.phone"),
                   sample("blood_glucose", "g1", now - timedelta(days=2), source=LINGO, mg_dl=90),
                   sample("blood_glucose", "g2", now - timedelta(days=2, minutes=5), source=LINGO, mg_dl=150),
                   sample("sleep", "s", now - timedelta(days=1, hours=16), now - timedelta(days=1, hours=9), offset=0, stages=[]),
                   sample("weight", "kg", now - timedelta(days=3), offset=0, kg=71.5),
                   *(sample("spo2", f"o{n}", now - timedelta(days=1, minutes=n), offset=0, percent=p) for n, p in enumerate((92, 98)))]
        self.assertEqual(self.own("POST", "/samples", {"zone": "UTC", "samples": records})[0], 200)
        self.assertEqual(self.own("POST", "/weights", {"id": "w", "weight_kg": 70.5, "zone": "UTC"})[0], 200)
        self.assertEqual(self.own("POST", "/meals", {"id": "m", "caption": "=2+3 and rice, “jollof”", "zone": "UTC"})[0], 200)
        self.data.labs.add(self.sade_id, JPEG, (now - timedelta(days=7)).date())

    def files(self, who=None):
        page = (who or self.sade).post(f"{self.copy}/files")
        self.assertEqual((page.status, page.headers["Content-Type"]), (200, "application/zip"))
        self.assertIn("attachment", page.headers["Content-Disposition"])
        return zipfile.ZipFile(io.BytesIO(page.body))

    @staticmethod
    def sheet(z, name):
        return list(csv.reader(io.StringIO(z.read(f"{name}.csv").decode("utf-8-sig"))))

    def owner_told(self):
        return [r["title"] for r in self.own("GET", "/reminders")[1]["reminders"] if "copy" in r["title"]]


class FileTests(Copies):
    def test_everything_from_the_start_is_in_the_files(self):
        self.fill()
        self.until(20, 5)
        self.took()
        z = self.files()
        self.assertIsNone(z.testzip())
        self.assertEqual([row[2] for row in self.sheet(z, "readings/steps")], ["steps", "4321.0", "2000.0", "1500.0"])
        self.assertEqual(self.sheet(z, "weights")[1:],
                         [["2026-12-05 15:00", "71.5", "com.google.android.apps.fitness"], ["2026-12-08 15:00", "70.5", "Typed in"]])
        self.assertEqual([row[2] for row in self.sheet(z, "readings/spo2")], ["% oxygen in the blood", "98.0", "92.0"])
        self.assertEqual(self.sheet(z, "doses")[1][:4], ["Amlodipine 5 mg", "2026-12-08 20:00", "1.0", "taken"])
        self.assertEqual(self.sheet(z, "conditions")[1][0], "Has had a stroke")
        meal = self.sheet(z, "meals")[1]
        self.assertEqual((meal[1], meal[3]), ("'=2+3 and rice, “jollof”", "1200"))
        (picture,) = [n for n in z.namelist() if n.endswith(".jpg")]
        self.assertEqual(z.read(picture), JPEG)
        self.assertEqual(self.sheet(z, "lab reports")[1][2], picture)

    def test_times_are_on_the_clock_where_it_happened(self):
        self.own("POST", "/samples", {"zone": "Africa/Lagos", "samples": [steps("a", self.s.clock.now, 1, offset=-6 * 3600)]})
        self.assertEqual(self.sheet(self.files(), "readings/steps")[1][:2], ["2026-12-08 09:00", "2026-12-08 09:15"])

    def test_neither_messages_nor_changes_nor_people_are_in_them(self):
        self.fill()
        self.own("POST", "/notifications/test", {})
        z = self.files()
        said = b"".join(z.read(n) for n in z.namelist())
        for word in (b"zz-alias", b"Sade", b"Mum", b"Grandma", b"Test from the coach", b"added_by"):
            self.assertNotIn(word, said)

    def test_a_table_is_in_the_files_or_left_out_on_purpose(self):
        read = set()
        rows = self.data.data.rows
        self.data.data.rows = lambda table, *a, **k: (read.add(table), rows(table, *a, **k))[1]
        Export(self.data, self.s.clock).files()
        circles = {t for t in schema.SCOPE}
        self.assertEqual(circles - read - set(LEFT_OUT), set())
        self.assertEqual(set(LEFT_OUT) - circles, set())

    def test_an_empty_circle_and_removed_things(self):
        self.fill()
        self.data.labs.remove(1, self.sade_id)
        self.own("DELETE", "/meals/m")
        names = self.files().namelist()
        self.assertFalse([n for n in names if "lab" in n or "meals" in n], names)


class PrintTests(Copies):
    def test_it_has_the_last_3_months_in_words_and_charts(self):
        self.fill()
        self.until(21, 5)
        page = self.sade.post(f"{self.copy}/print")
        self.assertEqual(page.status, 200)
        for said in ("Has had a stroke", "Amlodipine 5 mg", "Every day at 8 pm", "Average of the days 120 mg/dL. Lowest reading 90, highest 150",
                     "70.5 kg on 8 December 2026, 71.5 kg on 5 December 2026", "Blood oxygen (SpO2): lowest and highest by day From 92% to 98%, over 1 day",
                     "Average 2,000 steps a day, from 1 day", "Average 7.0 hours a night", "Test on 1 December 2026", "9 September 2026 to 8 December 2026"):
            with self.subTest(said):
                self.assertIn(said, page.text)
        self.assertNotIn("4,321", page.text)
        self.assertGreaterEqual(page.html.count("<svg"), 4)
        self.assertNotIn("style=", page.html)

    def test_days_the_app_was_off_are_named(self):
        self.own("POST", "/turn-off", {})
        self.s.clock.advance(days=5)
        self.own("POST", "/turn-on", {})
        self.assertIn("8 December 2026 to 13 December 2026: the app was turned off", self.sade.post(f"{self.copy}/print").text)
        self.own("POST", "/days-off", {"add": True})
        self.assertNotIn("turned off", self.sade.post(f"{self.copy}/print").text)

    def test_one_weight_and_one_day_off_are_said_once(self):
        self.own("POST", "/weights", {"id": "w", "weight_kg": 70.5, "zone": "UTC"})
        for on in ("/turn-off", "/turn-on"):
            self.own("POST", on, {})
        said = self.sade.post(f"{self.copy}/print").text
        self.assertIn("Weight 70.5 kg on 8 December 2026. ", said)
        self.assertIn("8 December 2026: the app was turned off", said)
        self.assertNotIn("8 December 2026 to 8 December 2026", said)

    def test_readings_at_a_sensors_limits_come_with_a_warning(self):
        self.own("POST", "/samples", {"samples": [sample("blood_glucose", "g", self.s.clock.now, source=LINGO, mg_dl=200)]})
        self.assertIn("may be further out", self.sade.post(f"{self.copy}/print").text)

    def test_an_empty_circle_has_a_page_too(self):
        page = self.sade.post(f"{self.copy}/print")
        self.assertEqual(page.status, 200)
        self.assertNotIn("oxygen", page.text)

    def test_what_was_typed_is_shown_as_text(self):
        self.add("<b>zz</b>")
        self.assertIn("<b>zz</b>", self.sade.post(f"{self.copy}/print").text)


class WhoTests(Copies):
    def test_a_primary_caregiver_can_and_the_owner_is_told_once(self):
        page = self.sade.get(self.copy)
        self.assertIn("Mum will be told that you saved a copy", page.text)
        self.assertIn(self.copy, self.sade.get(self.at).html)
        self.assertEqual(self.owner_told(), [])
        self.sade.post(f"{self.copy}/print")
        self.s.clock.advance(minutes=1)
        self.files()
        self.assertEqual(self.owner_told(), ["zz-alias saved a copy of your health data"])
        # Other caregivers don't see that.
        self.assertNotIn("saved a copy", repr(self.ask(self.token(self.tayo_id), "GET", "/reminders")[1]))

    def test_other_caregivers_the_admin_and_strangers_cant(self):
        self.assertNotIn(self.copy, self.tayo.get(self.at).html)
        for path in ("", "/print", "/files"):
            self.assertEqual(self.tayo.post(self.copy + path).status, 403 if path else 404)
        self.assertEqual(self.tayo.get(self.copy).status, 403)
        other = self.browser(self.coach.new_person("Stranger"))
        admin = self.browser(self.coach.store.admin())
        for who in (other, admin):
            self.assertEqual(who.post(f"{self.copy}/files").status, 404)

    def test_only_looking_makes_no_copy(self):
        for path in ("/print", "/files"):
            self.assertEqual(self.sade.get(self.copy + path).status, 404)

    def test_the_owner_can_also_while_coach_is_off_and_isnt_told(self):
        self.fill()
        self.assertIn("4321", repr(self.sheet(self.files(self.folake), "readings/steps")))
        self.own("POST", "/turn-off", {})
        self.assertEqual(self.folake.get(self.copy).status, 200)
        self.assertEqual(self.folake.post(f"{self.copy}/print").status, 200)
        self.assertIn("4321", repr(self.sheet(self.files(self.folake), "readings/steps")))
        self.assertEqual(self.folake.get(f"{self.at}/medicines").status, 428)
        self.assertEqual(self.sade.post(f"{self.copy}/files").status, 404)
        self.own("POST", "/turn-on", {})
        self.assertEqual(self.owner_told(), [])
