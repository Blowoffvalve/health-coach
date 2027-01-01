"""Lab reports, kept as pictures (#60)."""
import re
from datetime import date

from coach.errors import ApiError
from tests.harness import Browser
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


class PageTests(Labs):
    """Tayo is another caregiver, who can see but not change."""

    def setUp(self):
        super().setUp()
        self.tayo = self.browser(self.caregiver(owner_alias="Grandma"))
        self.list = f"{self.at}/lab-reports"

    def add(self, who=None, picture=JPEG, day="2026-12-01"):
        return (who or self.sade).upload(f"{self.list}/add", picture, tested_on=day)

    def test_a_caregiver_adds_one_and_everyone_sees_the_picture_as_it_was_sent(self):
        page = self.add()
        self.assertEqual(page.status, 200, page.text)
        self.assertIn("Test on 1 December 2026", page.text)
        for who in (self.sade, self.tayo, self.folake):
            there = who.get(self.list)
            self.assertIn("1 December 2026 1 page", there.text)
            picture = who.get(who.get(page.path).find('<img src="([^"]+)"'))
            self.assertEqual((picture.status, picture.body, picture.headers["Content-Type"]), (200, JPEG, "image/jpeg"))
            self.assertEqual((picture.headers["Cache-Control"], picture.headers["X-Content-Type-Options"]), ("no-store", "nosniff"))

    def test_everyone_in_the_circle_can_download_each_picture_as_it_was_sent(self):
        at = self.add().path
        self.sade.upload(f"{at}/pages", PNG)
        for who in (self.folake, self.sade, self.tayo):
            links = re.findall('href="([^"]+)"[^>]*>Download</a>', who.get(at).html)
            self.assertEqual(len(links), 2)
            for link, sent, kind, name in ((links[0], JPEG, "image/jpeg", "Lab report 2026-12-01 page 1.jpg"),
                                           (links[1], PNG, "image/png", "Lab report 2026-12-01 page 2.png")):
                file = who.get(link)
                self.assertEqual((file.status, file.body, file.headers["Content-Type"]), (200, sent, kind))
                self.assertEqual(file.headers["Content-Disposition"], f'attachment; filename="{name}"')
                self.assertEqual((file.headers["Cache-Control"], file.headers["X-Content-Type-Options"]), ("no-store", "nosniff"))

    def test_the_owner_isnt_told_about_a_download(self):
        at = self.add().path
        before = (self.folake.get("/people/mine/changes").text, self.coach.circle(self.circle).data.rows("to_do", "*"))
        self.assertEqual(self.tayo.get(f"{at}/pages/1/download").status, 200)
        self.assertEqual((self.folake.get("/people/mine/changes").text, self.coach.circle(self.circle).data.rows("to_do", "*")), before)

    def test_a_picture_that_is_gone_says_so_instead_of_downloading(self):
        at = self.add().path
        self.assertEqual(self.tayo.get(f"{at}/pages/2/download").status, 410)
        self.sade.post(f"{at}/remove")
        gone = self.tayo.get(f"{at}/pages/1/download")
        self.assertEqual((gone.status, gone.headers["Content-Disposition"]), (410, None))
        self.assertIn("This lab report has been removed", gone.text)

    def test_the_page_may_show_its_own_pictures_only(self):
        policy = self.add().headers["Content-Security-Policy"]
        self.assertIn("img-src 'self' blob:;", policy)

    def test_the_owner_adds_one_in_the_app(self):
        self.assertIn("My lab reports", self.folake.get("/people/mine/lab-reports").text)
        self.assertEqual(self.add(self.folake).status, 200)
        self.assertEqual(len(self.labs.all()), 1)

    def test_each_circle_page_leads_to_them(self):
        self.assertIn("Lab reports None yet", self.sade.get(self.at).text)
        self.add()
        self.assertIn("Lab reports Latest: 1 December 2026", self.sade.get(self.at).text)
        self.assertIn(f'href="{self.list}"', self.tayo.get(self.at).html)

    def test_more_pages_show_in_order(self):
        at = self.add().path
        page = self.sade.upload(f"{at}/pages", PNG)
        self.assertEqual((page.status, page.path), (200, at))
        self.assertEqual(page.html.count("<img"), 2)
        self.assertEqual(self.sade.get(f"{at}/pages/2").body, PNG)

    def test_removing_asks_first_and_then_it_is_gone_for_everyone(self):
        at = self.add().path
        asked = self.sade.get(f"{at}/remove")
        self.assertIn("The picture is deleted. Backup copies are gone about 7 days later. Mum and the others won’t see it any more either.", asked.text)
        self.assertEqual(asked.buttons, [("xx", "Yes, remove it"), ("o", "No, keep it")])
        self.assertIn(("x", "Remove this lab report"), self.sade.get(at).buttons)
        self.assertEqual(len(self.labs.all()), 1)
        self.assertIn("None yet", self.sade.post(f"{at}/remove").text)
        self.assertEqual(self.sade.get(at).status, 410)
        self.assertEqual(self.sade.upload(f"{at}/pages", PNG).status, 410)
        self.assertEqual(self.tayo.get(f"{at}/pages/1").status, 410)  # the app takes a 404 for a server that is down

    def test_who_can_only_look_has_no_buttons_and_is_refused(self):
        at = self.add().path
        for page in (self.tayo.get(self.list), self.tayo.get(at)):
            self.assertNotRegex(page.html, "<form|/add|/remove")
        for path in (f"{self.list}/add", f"{at}/remove"):
            self.assertEqual(self.tayo.get(path).status, 403)
        self.assertEqual([self.add(self.tayo).status, self.tayo.upload(f"{at}/pages", PNG).status, self.tayo.post(f"{at}/remove").status], [403] * 3)
        self.assertEqual([r.pages for r in self.labs.all()], [1])

    def test_nobody_outside_the_circle_sees_one(self):
        at = self.add().path
        admin = self.browser(self.coach.new_person("zz-admin", admin=True))
        for path in (self.list, at, f"{at}/pages/1", f"{at}/pages/1/download"):
            self.assertEqual(admin.get(path).status, 404)
            self.assertNotIn(b"zz-lab", Browser(self.s).get(path).body)

    def test_what_is_wrong_is_said_and_the_day_stays(self):
        for picture, day, said in ((b"%PDF-1.7", "2026-12-01", "Choose a picture first: JPEG, PNG or WebP"), (JPEG, "", "What day was the test?"),
                                   (JPEG, "2026-02-30", "Pick the day of the test"), (JPEG, "2026-12-09", "That day hasn’t come yet"),
                                   (JPEG.ljust(3 * 1024 * 1024 + 1, b"x"), "2026-12-01", "That picture is too large")):
            page = self.add(picture=picture, day=day)
            self.assertEqual((page.status, said in page.text), (422, True), page.text)
            self.assertIn(f'value="{day}"', page.html)
        self.assertEqual(self.labs.all(), [])

    def test_a_page_that_isnt_a_picture_is_refused_beside_the_others(self):
        page = self.sade.upload(f"{self.add().path}/pages", b"%PDF-1.7")
        self.assertEqual((page.status, page.html.count("<img")), (422, 1))
        self.assertIn("Choose a picture first", page.text)

    def test_only_someone_signed_in_can_send_a_large_one(self):
        big = JPEG.ljust(100_000, b"x")
        self.assertEqual(self.add(picture=big).status, 200)
        self.assertEqual(Browser(self.s).upload(f"{self.list}/add", big, tested_on="2026-12-01").status, 413)

    def test_one_too_large_to_be_read_is_called_a_picture(self):
        page = self.sade._ask("POST", f"{self.list}/add", b"", {"Content-Length": str(10 * 1024 * 1024 + 1)})
        self.assertEqual((page.status, "That picture is too large" in page.text), (413, True))

    def test_owners_who_havent_agreed_have_none(self):
        self.coach.circle(self.circle).data.record_consent("cloud_and_circle", False, "3", "", self.s.clock())
        self.assertEqual((self.sade.get(self.list).status, self.add().status), (428, 428))
