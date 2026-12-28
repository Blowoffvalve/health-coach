"""Lab reports, kept as pictures (#60)."""
from datetime import date

from coach.errors import ApiError
from tests.test_setup_pages import Pages

JPEG = b"\xff\xd8\xff\xe0 zz-lab page one"
PNG = b"\x89PNG\r\n\x1a\n zz-lab page two"
TESTED = date(2026, 12, 1)


class Labs(Pages):
    """Folake owns the circle, and Sade is her primary caregiver. It is Tuesday 8 December 2026, 15:00 where Folake is (UTC)."""

    def setUp(self):
        super().setUp()
        self.labs = self.coach.circle(self.circle).labs

    def refused(self, status, call, *args):
        with self.assertRaises(ApiError) as e:
            call(*args)
        self.assertEqual(e.exception.status, status)


class KeepingTests(Labs):
    def test_a_report_is_kept_as_the_picture_that_was_sent(self):
        report = self.labs.add(self.owner, JPEG, TESTED)
        [there] = self.labs.all()
        self.assertEqual((there.id, there.tested_on, there.pages), (report, TESTED, 1))
        self.assertEqual(self.labs.picture(report, 1), (JPEG, "image/jpeg"))

    def test_the_latest_test_comes_first(self):
        old = self.labs.add(self.owner, JPEG, date(2025, 3, 4))
        new = self.labs.add(self.owner, JPEG, TESTED)
        middle = self.labs.add(self.owner, JPEG, date(2026, 3, 4))
        self.assertEqual([r.id for r in self.labs.all()], [new, middle, old])

    def test_more_pages_go_after_the_first(self):
        report = self.labs.add(self.owner, JPEG, TESTED)
        self.labs.add_page(report, PNG)
        self.assertEqual([r.pages for r in self.labs.all()], [2])
        self.assertEqual(self.labs.picture(report, 2), (PNG, "image/png"))
        self.assertIsNone(self.labs.picture(report, 3))

    def test_a_removed_report_is_gone_with_its_pictures(self):
        first = self.labs.add(self.owner, JPEG, TESTED)
        kept = self.labs.add(self.owner, PNG, TESTED)
        self.labs.remove(first, self.owner)
        self.assertEqual([r.id for r in self.labs.all()], [kept])
        self.assertIsNone(self.labs.picture(first, 1))
        self.refused(404, self.labs.add_page, first, PNG)
        on_disk = b"".join(p.read_bytes() for p in self.s.path.parent.glob("coach.db*"))
        self.assertNotIn(b"zz-lab page one", on_disk)
        self.assertIn(b"zz-lab page two", on_disk)

    def test_an_open_page_cant_reach_another_report_by_the_id_of_a_removed_one(self):
        gone = self.labs.add(self.owner, JPEG, TESTED)
        self.labs.remove(gone, self.owner)
        self.assertNotEqual(self.labs.add(self.owner, PNG, TESTED), gone)

    def test_removing_it_twice_is_fine(self):
        report = self.labs.add(self.owner, JPEG, TESTED)
        self.labs.remove(report, self.owner)
        self.labs.remove(report, self.owner)

    def test_a_day_that_hasnt_come_yet_where_the_owner_is_is_refused(self):
        self.refused(400, self.labs.add, self.owner, JPEG, date(2026, 12, 9))
        self.coach.circle(self.circle).data.time_zone = "Pacific/Auckland"  # already the 9th there
        self.labs.add(self.owner, JPEG, date(2026, 12, 9))

    def test_only_pictures_are_taken(self):
        self.refused(400, self.labs.add, self.owner, b"%PDF-1.7", TESTED)
        report = self.labs.add(self.owner, JPEG, TESTED)
        self.refused(400, self.labs.add_page, report, b"%PDF-1.7")
        self.assertEqual([r.pages for r in self.labs.all()], [1])

    def test_there_is_room_for_20_pages_and_100_reports(self):
        report = self.labs.add(self.owner, JPEG, TESTED)
        for _ in range(19):
            self.labs.add_page(report, JPEG)
        self.refused(400, self.labs.add_page, report, JPEG)
        for _ in range(99):
            self.labs.add(self.owner, JPEG, TESTED)
        self.refused(400, self.labs.add, self.owner, JPEG, TESTED)
        self.labs.remove(report, self.owner)
        self.labs.add(self.owner, JPEG, TESTED)

    def test_another_circle_sees_none_of_it(self):
        report = self.labs.add(self.owner, JPEG, TESTED)
        other = self.coach.circle(self.coach.new_circle("Rose")).labs
        self.assertEqual((other.all(), other.picture(report, 1)), ([], None))
        other.remove(report, self.owner)
        self.assertEqual(len(self.labs.all()), 1)

    def test_no_model_sees_it(self):
        self.labs.add(self.owner, JPEG, TESTED)
        self.coach.tick()
        self.assertEqual((self.s.model.photos, self.s.model.seen), ([], []))

    def test_a_picture_can_be_3_mb_and_no_more(self):
        largest = JPEG.ljust(3 * 1024 * 1024, b"x")
        report = self.labs.add(self.owner, largest, TESTED)
        self.refused(413, self.labs.add_page, report, largest + b"x")
        self.refused(413, self.labs.add, self.owner, largest + b"x", TESTED)

    def test_who_removed_it_first_is_kept(self):
        sade = self.sade_id
        report = self.labs.add(self.owner, JPEG, TESTED)
        self.labs.remove(report, sade)
        self.labs.remove(report, self.owner)
        self.assertEqual(self.coach.circle(self.circle).data.rows("lab_report", "removed_by"), [(sade,)])
