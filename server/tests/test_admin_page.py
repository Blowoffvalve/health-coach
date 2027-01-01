"""The admin page: circles, people, links, pairing codes, signed-in browsers, modules and other people's bug reports (#70)."""
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from coach import totp
from coach.ntfy import Ntfy
from tests.harness import Browser, Stream
from tests.test_circles import MARKS, CircleApi, fill
from tests.test_web_sign_in import IPHONE, Web


class Admin(Web):
    def setUp(self):
        super().setUp()
        self.admin = self.coach.store.admin()
        self.secret = totp.new_secret()
        self.page = Browser(self.s)
        self.page.post("/in/" + self.coach.new_sign_in_link(self.admin))
        self.enter_code(secret=self.secret)
        self.here = f"/admin/circles/{self.circle}"

    def enter_code(self, **form):
        self.page.post("/admin/code", code=totp.code(self.secret, self.s.clock()), **form)

    def shared(self, page):
        """The path of the link a page offers to share."""
        url = page.find(r'id="link"[^>]* value="([^"]+)"')
        self.assertTrue(url.startswith(self.s.base + "/in/"), url)
        return url.removeprefix(self.s.base)

    def paired(self, page):
        code = page.find(r'class="num">([0-9 ]+)<').replace(" ", "")
        status, body = self.s.call("POST", "/pair", {"code": code})
        self.assertEqual(status, 200, body)
        return body["token"]


class CircleTests(Admin):
    def test_a_new_circle_gives_a_code_that_pairs_its_owners_phone(self):
        page = self.page.post("/admin/circles", account="Joseph Cole", owner_name="Joe")
        token = self.paired(page)
        self.assertEqual(self.s.call("GET", "/today", token=token)[0], 200)
        home = self.page.get("/admin")
        self.assertIn("Joseph Cole", home.text)
        circle = page.find(r'href="/admin/circles/([0-9]+)"')
        self.assertEqual(self.coach.store.owner_name(int(circle), self.admin), "Joe")

    def test_a_caregiver_can_get_a_circle_of_their_own(self):
        self.page.post("/admin/circles", person=self.amara, owner_name="Amara")
        self.assertIsNotNone(self.coach.store.own_circle(self.amara))
        # One each.
        self.assertEqual(self.page.post("/admin/circles", person=self.amara, owner_name="Again").status, 400)

    def test_sending_the_form_twice_makes_one_circle(self):
        form = {"account": "Joseph Cole", "owner_name": "Joe"}
        self.page.post("/admin/circles", **form)
        before = len(self.coach.store.circles())
        page = self.page.post("/admin/circles", **form)
        self.assertEqual((page.status, len(self.coach.store.circles())), (400, before))
        self.assertIn("There is already a Joseph Cole", page.text)

    def test_names_are_needed_and_shown_as_text(self):
        before = len(self.coach.store.circles())
        for account, name in (("", "Joe"), ("Joseph", " "), ("x" * 61, "Joe")):
            self.assertEqual(self.page.post("/admin/circles", account=account, owner_name=name).status, 400)
        self.assertEqual(len(self.coach.store.circles()), before)
        self.page.post("/admin/circles", account="<script>alert(1)</script>", owner_name="Joe")
        self.assertNotIn("<script>alert", self.page.get("/admin").html)
        self.assertIn("<script>alert(1)</script>", self.page.get("/admin").text)

    def test_a_circle_that_isnt_there(self):
        for path in ("/admin/circles/999", "/admin/circles/x", "/admin/nothing", f"{self.here}/people/999", "/admin/requests/9",
                     "/admin/phones/99", "/admin/circles/" + "9" * 40):
            with self.subTest(path):
                self.assertEqual(self.page.get(path).status, 404)

    def test_no_page_shows_health_data(self):
        fill(CircleApi(self, self.s, self.circle))
        for path in ("/admin", self.here, f"{self.here}/features", f"{self.here}/people/{self.amara}", f"{self.here}/add"):
            page = self.page.get(path)
            self.assertEqual(page.status, 200)
            for mark in {*MARKS, "zz-suya", "zz-brunch", "zz-lamp", "zz-bug"} - {"zz-"}:
                self.assertNotIn(mark, page.text, path)
        self.assertIn("Last sent data just now", self.page.get(self.here).text)


class PeopleTests(Admin):
    def test_adding_someone_new_gives_a_link_that_shows_them_the_circle(self):
        page = self.page.post(f"{self.here}/add", account="Ngozi Bennett", name="Ngozi", can_change="1")
        phone = Browser(self.s, IPHONE)
        phone.post(self.shared(page))
        self.assertIn("Folake", phone.get("/").text)
        self.assertIn("Ngozi Bennett Can change", self.page.get(self.here).text)

    def test_adding_someone_who_is_already_known(self):
        other = self.coach.new_circle("Bola")
        page = self.page.post(f"/admin/circles/{other}/add", person=self.amara, name="Auntie A", can_change="0")
        self.assertEqual(page.status, 200)
        self.assertEqual(self.coach.store.roles(self.amara, other), {"caregiver"})
        # Nor twice, nor the owner in their own.
        owner = self.coach.circle(other).data.owner_id
        for person in (self.amara, owner, 999):
            self.assertEqual(self.page.post(f"/admin/circles/{other}/add", person=person, name="A").status, 400)

    def test_removing_someone_ends_their_access_at_once_and_signs_them_out_if_nothing_is_left(self):
        other = self.coach.new_circle("Bola")
        self.coach.add_caregiver(other, self.amara, "Amara")
        self.coach.allow_caregiver(other, self.amara)
        phone, link = Browser(self.s), "/in/" + self.coach.new_sign_in_link(self.amara)
        phone.post("/in/" + self.coach.new_sign_in_link(self.amara))
        self.page.post(f"{self.here}/people/{self.amara}/remove")
        self.assertIn("You no longer see Mum’s health data", phone.get("/").text)
        self.assertEqual(phone.get(f"/people/{self.circle}").status, 404)
        self.assertIn("Bola", phone.get("/").text)
        self.page.post(f"/admin/circles/{other}/people/{self.amara}/remove")
        self.assertFalse(self.signed_in(phone))
        self.assertIn("stopped working", phone.get(link).text)
        self.assertNotIn("zz-Amara", self.page.get(self.here).text)

    def test_someone_the_admin_removed_can_come_back(self):
        self.page.post(f"{self.here}/people/{self.amara}/remove")
        self.page.post(f"{self.here}/add", person=self.amara, name="Amara", can_change="0")
        self.assertEqual(self.coach.store.roles(self.amara, self.circle), {"caregiver"})

    def test_an_admin_can_bring_back_someone_they_removed_from_their_own_circle(self):
        for _ in range(2):
            self.page.post("/admin/circles/1/add", person=self.amara, name="Amara", can_change="0")
            self.assertEqual(self.coach.store.roles(self.amara, 1), {"caregiver"})
            self.page.post(f"/admin/circles/1/people/{self.amara}/remove")

    def test_someone_the_owner_removed_waits_for_the_owner(self):
        owner = self.coach.circle(self.circle).data.owner_id
        self.coach.store.end_access(self.circle, self.amara, owner, self.s.clock())
        for _ in range(2):  # Removing and adding again is no way round it.
            page = self.page.post(f"{self.here}/add", person=self.amara, name="Amara", can_change="0")
            self.assertIn("has to allow", page.text)
            self.assertEqual(self.coach.store.roles(self.amara, self.circle), set())
            self.page.post(f"{self.here}/people/{self.amara}/remove")

    def test_sharing_a_link_and_signing_a_browser_out(self):
        person = f"{self.here}/people/{self.amara}"
        phone = Browser(self.s, IPHONE)
        phone.post(self.shared(self.page.post(f"/admin/people/{self.amara}/link")))
        page = self.page.get(person)
        self.assertIn("Safari on iPhone", page.text)
        self.page.post("/admin/sign-out", browser=page.find(r'name="browser" value="([^"]+)"'))
        self.assertFalse(self.signed_in(phone))

    def test_a_link_says_when_and_where_it_was_used(self):
        phone = Browser(self.s, IPHONE)
        phone.post("/in/" + self.coach.new_sign_in_link(self.amara))
        self.s.clock.advance(hours=2)
        self.coach.new_sign_in_link(self.amara)
        self.enter_code()
        text = self.page.get(f"{self.here}/people/{self.amara}").text
        self.assertIn("Used 2 hours ago, Safari on iPhone", text)
        self.assertIn("Not used yet", text)

    def test_the_admin_gets_links_for_their_own_browsers(self):
        self.assertIn("Chrome on Android", self.page.get("/admin/you").text)
        self.assertIn("/in/", self.shared(self.page.post(f"/admin/people/{self.admin}/link")))

    def test_links_say_the_address_the_server_is_told(self):
        self.coach.url = "https://coach.example"
        page = self.page.post(f"/admin/people/{self.amara}/link")
        self.assertIn("https://coach.example/in/", page.html)


class RequestTests(Admin):
    def test_a_request_is_shown_as_typed_and_answered_with_a_link(self):
        phone = Browser(self.s)
        phone.post("/ask", name="Danny")
        home = self.page.get("/admin")
        self.assertIn("“Danny” asks for a link", home.text)
        self.assertIn("not checked", home.text)
        request = home.find(r'href="(/admin/requests/[0-9]+)"')
        self.assertIn("zz-Amara In 1 circle", self.page.get(request).text)
        self.assertEqual(self.page.post(f"{request}/share").status, 400)
        phone.post(self.shared(self.page.post(f"{request}/share", person=self.amara)))
        self.assertTrue(self.signed_in(phone))
        self.assertNotIn("Danny", self.page.get("/admin").text)

    def test_a_request_can_be_ignored(self):
        Browser(self.s).post("/ask", name="Danny")
        request = self.page.get("/admin").find(r'href="(/admin/requests/[0-9]+)"')
        self.page.post(f"{request}/ignore")
        self.assertNotIn("Danny", self.page.get("/admin").text)


class PhoneTests(Admin):
    def test_a_new_code_replaces_the_phone_and_a_phone_can_be_unpaired(self):
        old = self.s.pair(self.circle)
        page = self.page.post(f"{self.here}/pair")
        self.assertIn("switches the old one off", page.text)
        new = self.paired(page)
        self.assertEqual([self.s.call("GET", "/today", token=t)[0] for t in (old, new)], [401, 200])
        with Stream(self.s, new) as stream:
            stream.backlog()
            confirm = self.page.get(self.here).find(r'href="(/admin/phones/[0-9]+)"')
            self.assertEqual(self.page.get(confirm).buttons, [("xx", "Unpair"), ("o", "Cancel")])
            self.assertNotIn("xx", dict(self.page.get(self.here).buttons))
            waiting = self.coach.new_pairing_code(circle=self.circle)
            self.page.post(f"{confirm}/unpair")
            with self.assertRaises(EOFError):
                stream.message()
        self.assertEqual(self.s.call("GET", "/today", token=new)[0], 401)
        self.assertEqual(self.s.call("POST", "/pair", {"code": waiting})[0], 403)
        self.assertIn("No phone", self.page.get(self.here).text)

    def test_the_admins_read_only_token_can_be_unpaired_too(self):
        self.s.pair()
        code = self.coach.new_pairing_code(read_only=True)
        token = self.s.call("POST", "/pair", {"code": code})[1]["token"]
        text = self.page.get("/admin/circles/1").text
        self.assertIn("Read-only token", text)
        confirm = self.page.get("/admin/circles/1").find(r'href="(/admin/phones/[0-9]+)"[^>]*><span><strong>Read-only')
        self.page.post(f"{confirm}/unpair")
        self.assertEqual(self.s.call("GET", "/today", token=token)[0], 401)


class ModuleTests(Admin):
    def test_modules_switch_per_circle(self):
        other = self.coach.new_circle("Bola")
        page = self.page.post(f"{self.here}/features", module="walk", on="0")
        self.assertIn("Walk reminder Off", page.text)
        self.assertIn("Glucose On", page.text)
        self.assertNotIn("Off", self.page.get(f"/admin/circles/{other}/features").text)
        self.assertIn("Walk reminder On", self.page.post(f"{self.here}/features", module="walk", on="1").text)
        self.assertEqual(self.page.post(f"{self.here}/features", module="nothing", on="1").status, 400)


class ProblemTests(Admin):
    def test_other_peoples_reports_wait_here_until_done(self):
        app = CircleApi(self, self.s, self.circle)
        app.ok("POST", "/bugs", {"id": "one", "text": "The big button\ndid nothing"})
        CircleApi(self, self.s).ok("POST", "/bugs", {"text": "zz-mine"})
        self.assertIn("1 problem report", self.page.get("/admin").text)
        page = self.page.get("/admin/reports")
        self.assertIn("The big button did nothing", page.text)
        self.assertIn("Copy the text", page.text)
        self.assertNotIn("zz-mine", page.text)
        person = self.coach.circle(self.circle).data.owner_id
        self.page.post("/admin/reports/done", person=person, report="one")
        self.assertNotIn("The big button", self.page.get("/admin/reports").text)
        # Their app still lists what they sent.
        self.assertEqual(len(app.ok("GET", "/bugs")["bugs"]), 1)


class EveryPageTests(Admin):
    def test_nothing_works_without_a_code_or_for_anyone_else(self):
        caregiver, no_code = Browser(self.s), Browser(self.s)
        caregiver.post("/in/" + self.coach.new_sign_in_link(self.amara))
        no_code.post("/in/" + self.coach.new_sign_in_link(self.admin))
        phone = CircleApi(self, self.s, self.circle)
        phone.ok("POST", "/bugs", {"id": "one", "text": "zz-report"})
        Browser(self.s).post("/ask", name="Danny")
        dump = lambda: self.coach.store.read(
            "SELECT (SELECT COUNT(*) FROM circle), (SELECT COUNT(*) FROM person), (SELECT COUNT(*) FROM membership WHERE ended_at IS NULL),"
            " (SELECT COUNT(*) FROM one_time_code), (SELECT COUNT(*) FROM phone WHERE revoked_at IS NULL),"
            " (SELECT SUM(is_on) FROM circle_module), (SELECT COUNT(*) FROM sign_in_request WHERE handled_at IS NULL),"
            " (SELECT COUNT(*) FROM bug_report WHERE done_at IS NULL)")
        before = dump()
        person = f"{self.here}/people/{self.amara}"
        for path, form in (("/admin/circles", {"account": "A", "owner_name": "A"}), (f"{self.here}/pair", {}),
                           (f"{self.here}/add", {"account": "A", "name": "A"}), (f"{person}/remove", {}),
                           (f"/admin/people/{self.amara}/link", {}), ("/admin/phones/1/unpair", {}),
                           (f"{self.here}/features", {"module": "walk", "on": "0"}), ("/admin/requests/1/share", {"person": self.amara}),
                           ("/admin/requests/1/ignore", {}), ("/admin/reports/done", {"person": 2, "report": "one"})):
            for who, browser in (("caregiver", caregiver), ("no code", no_code), ("nobody", Browser(self.s))):
                with self.subTest(path, who=who):
                    page = browser.post(path, **form)
                    self.assertNotIn("Folake", page.text)
                    self.assertEqual(dump(), before)
        for path in ("/admin", "/admin/you", self.here, person, "/admin/reports", "/admin/requests/1", "/admin/phones/1"):
            for browser in (caregiver, no_code):
                self.assertNotRegex(browser.get(path).text, "Folake|zz-|Danny")


class NtfyTests(unittest.TestCase):
    def test_a_message_goes_to_the_topic_with_nothing_else_in_it(self):
        got = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                got.append((self.path, dict(self.headers), self.rfile.read(int(self.headers["Content-Length"])).decode()))
                self.send_response(200)
                self.end_headers()

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.handle_request, daemon=True).start()
        Ntfy(f"http://127.0.0.1:{server.server_address[1]}/topic", "secret").send("Family coach", "Someone is asking to sign in.")
        [(path, headers, body)] = got
        self.assertEqual((path, body, headers["Title"], headers["Authorization"]),
                         ("/topic", "Someone is asking to sign in.", "Family coach", "Bearer secret"))
        self.assertFalse({"Click", "Actions", "Attach"} & set(headers))


if __name__ == "__main__":
    unittest.main()
