"""Adding someone to a circle, removing them and leaving it, and who is told (#74)."""
import re
import unittest

from coach import totp
from tests.harness import Browser
from tests.test_admin_page import Admin
from tests.test_setup_pages import Pages
from tests.test_web_sign_in import IPHONE


class Access(Pages):
    """Folake's circle: Sade is a primary caregiver in a browser ("Mum" to her). Folake uses the app."""

    def setUp(self):
        super().setUp()
        self.guest = Browser(self.s, IPHONE)

    def invite(self, name="Femi", can_change="0"):
        """The path of the invitation Folake sends from the app."""
        self.folake.post("/people/mine/who/add", name=name)
        page = self.folake.post("/people/mine/who/add", name=name, can_change=can_change)
        self.assertEqual(page.status, 200, page.text)
        return page.find(r'href="coach://share\?text=[^"]*(join%2F[\w-]+)"').replace("%2F", "/").join(("/", ""))

    def join(self, name="Femi Ade", browser=None, **invitation):
        return (browser or self.guest).post(self.invite(**invitation), name=name)

    def waiting(self):
        """The to-dos on Folake's Home that ask about someone, or tell her about them."""
        self.coach.tick()
        return [r for r in self.ask(self.phone, "GET", "/reminders")[1]["reminders"] if "caregiver" in r]

    def answer(self, what):
        (asked,) = [r for r in self.waiting() if r["id"].startswith("allow-")]
        return self.folake.post(f"/people/mine/who/{asked['caregiver']['id']}/{what}")

    def person(self, name):
        return self.folake.get("/people/mine/who").find(rf'href="/people/{self.circle}/who/(\d+)[^"]*"><span><strong>{name}')


class InvitationTests(Access):
    def test_the_owner_is_asked_a_name_then_what_they_can_do_with_no_picked(self):
        self.assertIn("Add someone", self.folake.get("/people/mine/who").text)
        self.assertIn("Their name, as you say it", self.folake.get("/people/mine/who/add").text)
        page = self.folake.post("/people/mine/who/add", name="Femi")
        self.assertIn("Can Femi change your reminders and medicines?", page.text)
        self.assertRegex(page.html, 'name="can_change" value="0" checked')
        self.assertEqual(self.folake.post("/people/mine/who/add", name=" ").status, 400)

    def test_who_joins_sees_nothing_until_the_owner_allows_it(self):
        self.assertEqual(self.join().path, "/time")
        page = self.guest.get("/")
        self.assertIn("Waiting for Folake", page.text)
        self.assertNotIn("/people/", page.html)
        self.assertEqual(self.guest.get(self.at).status, 404)
        (asked,) = self.waiting()
        self.assertEqual((asked["title"], asked["body"]), ("Femi has joined", "Femi can't see anything until you allow it."))
        self.answer("allow")
        self.assertEqual(self.waiting(), [])
        self.assertIn("Folake", self.guest.get("/").text)
        self.assertEqual(self.guest.get(self.at).status, 200)
        self.assertEqual(self.guest.get(f"{self.at}/features").status, 403)

    def test_someone_who_may_change_things_can_once_allowed(self):
        self.join(can_change="1")
        self.answer("allow")
        self.assertEqual(self.guest.get(f"{self.at}/features").status, 200)

    def test_dont_allow_leaves_them_with_nothing_and_they_are_told(self):
        self.join()
        self.answer("stop")
        self.assertEqual(self.guest.get(self.at).status, 404)
        self.assertIn("Folake’s health data isn’t shared with you", self.guest.get("/").text)
        self.assertEqual(self.waiting(), [])
        self.assertNotIn("Femi", self.sade.get("/").text)

    def test_the_owner_sees_the_name_typed_by_whoever_used_the_link(self):
        self.join(name="Bob Smith")
        page = self.folake.get(f"/people/mine/who/{self.waiting()[0]['caregiver']['id']}/allow")
        self.assertIn("Let Femi see your health data?", page.text)
        self.assertIn("“Bob Smith”", page.text)
        # Nobody else's name for themselves is shown to anyone.
        self.assertNotIn("Bob", self.folake.get("/people/mine/who").text)

    def test_an_invitation_works_once_for_48_hours_and_opening_it_uses_nothing_up(self):
        link, late = self.invite(), self.invite("Late")
        for _ in range(2):
            page = Browser(self.s, "WhatsApp/2.24").get(link)
            self.assertIn("Folake has invited you", page.text)
            self.assertNotIn("Femi", page.html)
        self.guest.post(link, name="Femi Ade")
        other = Browser(self.s)
        self.assertEqual((other.get(link).status, other.post(link, name="Eve").status), (410, 410))
        self.s.clock.advance(hours=48)
        self.assertEqual(other.post(late, name="Eve").status, 410)

    def test_a_name_is_needed_to_join_and_a_wrong_try_doesnt_use_it_up(self):
        link = self.invite()
        self.assertEqual(self.guest.post(link, name=" ").status, 400)
        self.assertEqual(self.guest.post(link, name="Femi Ade").path, "/time")
        self.assertIn("Waiting for", self.guest.get("/").text)

    def test_someone_signed_in_joins_as_themselves(self):
        other = self.coach.new_circle("Bola", confirmed=True)
        person = self.coach.new_person("zz-femi")
        self.coach.add_caregiver(other, person, "Femi")
        self.coach.allow_caregiver(other, person)
        femi, people = self.browser(person), len(self.coach.store.accounts())
        link = self.invite()
        self.assertEqual(femi.post(link).status, 400)
        page = femi.post(link, name="Olufemi")
        self.assertIn("Waiting for Folake", page.text)
        self.assertIn("Bola", page.text)
        self.assertEqual(len(self.coach.store.accounts()), people)
        page = self.folake.get(f"/people/mine/who/{person}/allow")
        self.assertIn("“Olufemi”", page.text)
        self.assertNotIn("zz-femi", page.text)
        self.assertEqual(self.coach.store.account_name(person), "zz-femi")

    def test_nobody_joins_twice_nor_their_own_circle(self):
        link = self.invite()
        self.assertIn("in this circle already", self.sade.post(link, name="Sade").text)
        self.assertIn("your own", self.browser(self.owner).post(link, name="Folake").text)
        self.assertEqual(self.guest.post(link, name="Femi").path, "/time")
        self.assertIn("Waiting for", self.guest.get("/").text)

    def test_only_the_owner_adds_or_answers(self):
        self.join()
        person = self.waiting()[0]["caregiver"]["id"]
        for method, path in (("get", "who"), ("get", "who/add"), ("post", "who/add"), ("get", f"who/{person}/allow"),
                             ("post", f"who/{person}/allow"), ("post", f"who/{person}/stop")):
            with self.subTest(path):
                self.assertEqual(getattr(self.sade, method)(f"{self.at}/{path}").status, 403)
        self.assertEqual(self.coach.store.roles(person, self.circle), set())

    def test_an_owner_nobody_has_named_says_what_they_are_called(self):
        circle = self.coach.new_circle()
        owner = self.app(self.s.pair(circle))
        self.assertIn("What should they call you?", owner.get("/people/mine/who/add").text)
        page = owner.post("/people/mine/who/add", name="Femi", owner_name="Rose", can_change="0")
        self.assertIn("Rose has invited you", self.guest.get("/" + page.find(r"(join%2F[\w-]+)").replace("%2F", "/")).text)

    def test_in_a_browser_the_link_is_there_to_copy(self):
        page = self.browser(self.owner).post(f"{self.at}/who/add", name="Femi", can_change="0")
        self.assertRegex(page.html, r'id="link"[^>]* value="http[^"]+/join/[\w-]+"')
        self.assertNotIn("coach://", page.html)


class EndingTests(Access):
    """Femi is let in too. To Femi the owner is "Folake", to Sade she is "Mum"."""

    def setUp(self):
        super().setUp()
        self.join()
        self.answer("allow")
        self.femi = int(self.person("Femi"))
        self.sade.post("/read", id=self.sade.get("/").find('name="id" value="([0-9]+)"'))

    def test_the_primary_caregivers_were_told_who_was_added(self):
        other = Browser(self.s)
        other.post(self.invite("Bisi"), name="Bisi A")
        self.assertNotIn("Bisi", self.sade.get("/").text)
        self.answer("allow")
        self.assertIn("Mum added Bisi, who can now see Mum’s health data.", self.sade.get("/").text)
        self.assertNotIn("Bisi", self.guest.get("/").text)

    def stop(self, person=None):
        return self.folake.post(f"/people/mine/who/{person or self.femi}/stop")

    def test_the_owner_stops_sharing_and_it_ends_at_once_in_every_browser(self):
        second = self.browser(self.femi)
        page = self.folake.get(f"/people/mine/who/{self.femi}")
        self.assertIn("Can’t change anything", page.text)
        page = self.folake.get(f"/people/mine/who/{self.femi}/stop")
        self.assertIn("Femi and the others are told it ended, but not that it was you.", page.text)
        page = self.stop()
        self.assertIn("Femi can’t see your health data any more zz-alias still can. Femi can only come back if you allow it.", page.text)
        for browser in (self.guest, second):
            self.assertEqual((browser.get(self.at).status, browser.get(f"{self.at}/changes").status,
                              browser.post(f"{self.at}/name", name="X").status), (404, 404, 404))
            self.assertIn("You no longer see Folake’s health data.", browser.get("/").text)

    def test_a_request_from_an_open_page_or_a_phone_is_refused_too(self):
        phone = self.token(self.sade_id)
        self.assertEqual(self.ask(phone, "GET", "/today")[0], 200)
        self.sade.get(f"{self.at}/home")
        self.stop(self.sade_id)
        self.assertEqual(self.sade.post(f"{self.at}/home", home="full").status, 404)
        self.assertEqual(self.ask(phone, "GET", "/today")[0], 404)
        self.assertEqual(self.coach.circle(self.circle).data.home, "simple")

    def test_everyone_else_is_told_in_their_own_words_but_not_who_did_it(self):
        told = {}
        for by in ("owner", "caregiver", "admin"):
            if by == "owner":
                self.stop()
            elif by == "caregiver":
                self.guest.post(f"{self.at}/leave")
            else:
                self.coach.access.end(self.circle, self.femi, self.coach.store.admin())
            page = self.sade.get("/")
            told[by] = re.sub("[0-9]+", "", page.html)
            self.assertIn("Femi no longer sees Mum’s health data.", page.text)
            self.sade.post("/read", id=page.find('name="id" value="([0-9]+)"'))
            self.assertNotIn("Femi", self.sade.get("/").text)
            self.assertIn("You no longer see Folake’s health data.", self.guest.get("/").text)
            # In again for the next one.
            self.join()
            self.answer("allow")
            self.femi = int(self.person("Femi"))
            self.sade.post("/read", id=self.sade.get("/").find('name="id" value="([0-9]+)"'))
        self.assertEqual(len(set(told.values())), 1)

    def test_the_owner_is_told_on_home_unless_they_did_it(self):
        self.guest.post(f"{self.at}/leave")
        (told,) = self.waiting()
        self.assertEqual((told["title"], told["body"], told["caregiver"]),
                         ("Femi no longer sees your health data", "zz-alias still can.", {"id": self.femi, "name": "Femi"}))
        self.stop(self.sade_id)
        self.assertEqual(self.waiting(), [told])

    def test_caregivers_cant_tell_from_the_owners_to_dos_who_ended_it(self):
        self.guest.post(f"{self.at}/leave")
        self.waiting()
        self.assertNotIn("Femi", repr(self.ask(self.token(self.sade_id), "GET", "/reminders")))

    def test_what_a_caregiver_is_told_isnt_sent_to_the_owners_phone(self):
        before = self.ask(self.phone, "GET", "/notifications")[1]
        self.stop()
        self.assertEqual(self.ask(self.phone, "GET", "/notifications")[1], before)
        self.ask(self.phone, "POST", "/notifications/delivered", {"id": 10**6})
        self.assertIn("Femi no longer sees", self.sade.get("/").text)

    def test_someone_with_nothing_left_is_signed_out_once_they_have_read_it(self):
        self.stop()
        page = self.guest.get("/")
        self.assertNotIn("Your people", page.text)
        self.assertIn("Nobody is sharing", self.guest.post("/read", id=page.find('name="id" value="([0-9]+)"')).text)
        self.assertIn("You need a sign-in link", self.guest.get("/").text)

    def test_nobody_says_ok_for_someone_else(self):
        self.stop()
        notice = self.sade.get("/").find('name="id" value="([0-9]+)"')
        self.guest.post("/read", id=notice)
        self.assertIn("Femi no longer sees", self.sade.get("/").text)

    def test_the_last_step_has_the_filled_red_button_and_the_one_before_it_an_outline(self):
        stop = f"/people/mine/who/{self.femi}"
        self.assertIn(f'<a class="b x" href="{self.at}/who/{self.femi}/stop">', self.folake.get(stop).html)
        self.assertIn('<button class="b xx">Stop sharing with Femi</button>', self.folake.get(f"{stop}/stop").html)
        self.guest.post(f"{self.at}/alerts", asked="")  # which alerts they want, asked before the page opens the first time
        self.assertIn(f'<a class="b x" href="{self.at}/leave">', self.guest.get(self.at).html)
        self.assertIn('<button class="b xx">Leave</button>', self.guest.get(f"{self.at}/leave").html)

    def test_leaving_says_who_is_told_and_that_nobody_else_can_change_things(self):
        page = self.sade.get(f"{self.at}/leave")
        self.assertIn("Mum and Femi are told that your access ended.", page.text)
        self.assertIn("You’re the only one besides Mum who can change", page.text)
        self.assertNotIn("only one", self.guest.get(f"{self.at}/leave").text)
        self.sade.post(f"{self.at}/leave")
        self.assertEqual(self.sade.get(self.at).status, 404)

    def test_leaving_one_circle_keeps_the_other(self):
        other = self.coach.new_circle("Bola")
        self.coach.add_caregiver(other, self.femi, "F")
        self.coach.allow_caregiver(other, self.femi)
        page = self.guest.post(f"{self.at}/leave")
        self.assertIn("Your people You no longer see Folake’s health data.", page.text)
        self.assertEqual(self.guest.get(f"/people/{other}").status, 200)

    def test_someone_the_owner_removed_cant_come_back_as_someone_else(self):
        self.ask(self.token(self.sade_id), "PUT", "/settings/modules", {"walk": True})
        self.stop(self.sade_id)
        self.sade.post(self.invite("Bisi", can_change="1"), name="Bisi A")
        (asked,) = self.waiting()
        self.assertEqual(asked["title"], "zz-alias has joined")
        page = self.folake.get(f"/people/mine/who/{self.sade_id}/allow").text
        self.assertIn("zz-alias has joined with the link you sent to Bisi.", page)
        self.assertIn("You stopped sharing with zz-alias before, or didn’t allow it.", page)
        # Nor does their record get another name.
        self.assertEqual({c["by"] for c in self.ask(self.phone, "GET", "/settings/changes")[1]["changes"]}, {"zz-alias"})

    def test_a_caregiver_can_leave_before_the_owner_has_agreed(self):
        with self.coach.store.transaction() as db:
            db.execute("DELETE FROM consent WHERE circle_id = ?", (self.circle,))
        page = self.guest.get(self.at)
        self.assertEqual(page.status, 428)
        self.assertIn(f'href="{self.at}/leave"', page.html)
        self.assertEqual(self.guest.get(f"{self.at}/leave").status, 200)
        self.guest.post(f"{self.at}/leave")
        self.assertIsNone(self.coach.store.caregiver(self.circle, self.femi))
        self.assertNotIn("/leave", self.folake.get(self.at).html)

    def test_an_owner_cant_leave(self):
        self.assertEqual((self.folake.get("/people/mine/leave").status, self.folake.post("/people/mine/leave").status), (404, 404))

    def test_with_nobody_left_the_owner_is_told_so(self):
        self.stop()
        page = self.stop(self.sade_id)
        self.assertIn("Nobody can see it now. Nobody is told if you don’t answer a medicine reminder.", page.text)
        self.assertIn("Nobody. Right now, nobody is told", self.folake.get("/people/mine/who").text)

    def test_the_circles_page_says_who_is_in_it_and_takes_a_name(self):
        page = self.sade.get(self.at)
        self.assertIn("You Can see it, and can change reminders and medicines Femi Can see it", page.text)
        self.assertEqual(self.sade.post(f"{self.at}/name", name="Mama").path, self.at)
        self.assertIn("Mama", self.sade.get("/").text)
        self.assertIn("Folake", self.guest.get("/").text)

    def test_the_app_can_stop_sharing_in_one_tap(self):
        self.assertEqual(self.ask(self.phone, "POST", f"/caregivers/{self.femi}/stop", {}), (200, {"stopped": self.femi}))
        self.assertEqual(self.guest.get(self.at).status, 404)
        for nobody in (self.femi, 999, "x"):
            self.assertEqual(self.ask(self.phone, "POST", f"/caregivers/{nobody}/stop", {})[0], 404)
        self.assertIn("Femi can’t see your health data any more", self.folake.get(f"/people/mine/who/{self.femi}/stopped").text)


class AdminTests(Admin):
    def setUp(self):
        super().setUp()
        self.phone = self.s.pair(self.circle)
        self.owner = self.coach.circle(self.circle).data.owner_id

    def home(self, token=None):
        return [(r["title"], r["body"], r.get("caregiver")) for r in
                self.s.call("GET", "/reminders", token=token or self.phone)[1]["reminders"] if "Ngozi" in repr(r) or "Amara" in repr(r)]

    def add(self, **who):
        return self.page.post(f"{self.here}/add", name="Ngozi", **{"account": "Ngozi Bennett", "can_change": "0", **who})

    def test_the_owner_is_told_whom_the_admin_added(self):
        self.add()
        person = self.coach.store.caregivers(self.circle)[0].person_id
        self.assertEqual(self.home(), [("Ngozi can now see your health data", "Ngozi can't change anything.", {"id": person, "name": "Ngozi"})])
        # Stopping there takes the question away.
        self.s.call("POST", f"/caregivers/{person}/stop", {}, token=self.phone)
        self.assertEqual(self.home(), [])

    def test_someone_the_owner_removed_waits_for_allow_on_home(self):
        self.s.call("POST", f"/caregivers/{self.amara}/stop", {}, token=self.phone)
        for _ in range(2):
            self.page.post(f"{self.here}/add", person=self.amara, name="Amara", can_change="1")
            self.assertEqual(self.coach.store.roles(self.amara, self.circle), set())
            self.assertEqual([title for title, *_ in self.home()], ["Let Amara see your health data again?"])
            self.page.post(f"{self.here}/people/{self.amara}/remove")
            self.assertEqual(self.home(), [])
        self.page.post(f"{self.here}/add", person=self.amara, name="Amara", can_change="1")
        folake = Browser(self.s)
        folake.cookies["coach_phone"] = self.phone
        self.assertIn("You stopped sharing with Amara before", folake.get(f"/people/mine/who/{self.amara}/allow").text)
        folake.post(f"/people/mine/who/{self.amara}/allow")
        self.assertEqual(self.coach.store.roles(self.amara, self.circle), {"caregiver", "primary caregiver"})

    def test_only_the_admin_sees_who_ended_it(self):
        self.add()
        ngozi = next(c.person_id for c in self.coach.store.caregivers(self.circle) if c.alias == "Ngozi")
        self.coach.access.end(self.circle, ngozi, ngozi)
        self.coach.access.end(self.circle, self.amara, self.owner)
        text = self.page.get(f"{self.here}/ended").text
        self.assertIn("Ngozi Bennett Left by themselves, just now", text)
        self.assertIn(f"zz-Amara Ended by {self.coach.store.account_name(self.owner)}, just now. Coming back needs the owner’s Allow", text)
        self.assertIn(f'href="{self.here}/ended"', self.page.get(self.here).html)

    def test_the_admin_is_told_in_their_app_and_on_the_admin_page(self):
        app = self.s.pair()
        self.coach.access.end(self.circle, self.amara, self.owner)
        whose = self.coach.store.account_name(self.owner)
        self.assertEqual(self.home(app), [(f"zz-Amara no longer sees {whose}'s health data", "The admin page says who ended it.", None)])
        self.assertIn(f"zz-Amara no longer sees {whose}’s data", self.page.get("/admin").text)
        self.s.clock.advance(days=15)
        self.page.post("/admin/code", code=totp.code(self.secret, self.s.clock()))
        self.assertNotIn("zz-Amara no longer", self.page.get("/admin").text)

    def test_the_admin_isnt_told_what_they_did_themselves(self):
        app = self.s.pair()
        self.page.post(f"{self.here}/people/{self.amara}/remove")
        self.assertEqual(self.home(app), [])

    def test_the_admin_is_told_when_the_last_primary_caregiver_goes(self):
        self.assertIn("Folake has no primary caregiver", self.page.get("/admin").text)
        self.assertNotIn("Owner has no primary", self.page.get("/admin").text)  # Nobody has ever been in that one.
        bisi = self.caregiver("Bisi", primary=True)
        self.assertNotIn("no primary caregiver", self.page.get("/admin").text)
        app = self.s.pair()
        self.coach.access.end(self.circle, bisi, bisi)
        self.assertIn("has no primary caregiver", self.page.get("/admin").text)
        self.assertIn("No caregiver can change reminders and medicines there now.", repr(self.s.call("GET", "/reminders", token=app)))
        # Still so while a former one waits, or comes back only to see.
        self.coach.add_caregiver(self.circle, bisi, "Bisi", primary=True)
        self.assertIn("has no primary caregiver", self.page.get("/admin").text)
        self.caregiver("Sade", primary=True)
        self.assertNotIn("no primary caregiver", self.page.get("/admin").text)

    def test_the_admins_own_caregivers_dont_see_what_happens_in_other_circles(self):
        viewer = self.caregiver("Viewer", circle=1)
        token = self.s.call("POST", "/pair", {"code": self.coach.new_pairing_code(person=viewer)})[1]["token"]
        self.coach.access.end(self.circle, self.amara, self.owner)
        self.assertNotIn("zz-Amara", repr(self.s.call("GET", "/circles/1/reminders", token=token)))


if __name__ == "__main__":
    unittest.main()
