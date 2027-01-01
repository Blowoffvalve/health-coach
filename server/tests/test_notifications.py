"""Notifications: the stream the app holds open, the daily cap and its priority, and the tone check."""
import unittest
from datetime import datetime, timezone

from coach.engine import Candidate, reminders
from coach.schema import utc_text
from tests.harness import Server, Stream

MORNING = datetime(2026, 12, 8, 8, 0, tzinfo=timezone.utc)


def prompt(kind, key, title="Lunch time?", body="Send a photo of your plate when you eat.", screen="camera"):
    return Candidate(kind, key, title, body, screen)


class Rules:
    """Stands in for the later tickets' rules: proposes whatever the test queues, on every tick."""

    def __init__(self):
        self.proposals = []

    def __call__(self, state):
        return list(self.proposals)


def sent(s, token, zone="UTC"):
    return [(m["kind"], m["title"]) for m in s.call("GET", f"/notifications?zone={zone}", token=token)[1]["notifications"]]


class ChannelTests(unittest.TestCase):
    def test_a_test_message_reaches_an_open_stream(self):
        with Server() as s:
            token = s.pair()
            with Stream(s, token) as stream:
                self.assertEqual(stream.status, 200)
                self.assertEqual(stream.backlog(), [])
                self.assertEqual(s.call("POST", "/notifications/test", {}, token=token)[0], 200)
                message = stream.message()
            self.assertEqual(message["kind"], "test")
            self.assertEqual(message["screen"], "home")
            self.assertTrue(message["title"] and message["body"])

    def test_messages_sent_while_disconnected_arrive_on_reconnect(self):
        with Server() as s:
            token = s.pair()
            first = s.call("POST", "/notifications/test", {}, token=token)[1]
            second = s.call("POST", "/notifications/test", {}, token=token)[1]
            # A phone that never connected gets both.
            with Stream(s, token) as stream:
                self.assertEqual([m["id"] for m in stream.backlog()], [first["id"], second["id"]])
            # One that showed the first, then dropped, gets the rest.
            with Stream(s, token, last_id=first["id"]) as stream:
                self.assertEqual([m["id"] for m in stream.backlog()], [second["id"]])
            # Having shown both, it gets nothing again, with or without saying so.
            with Stream(s, token, last_id=second["id"]) as stream:
                self.assertEqual(stream.backlog(), [])
            with Stream(s, token) as stream:
                self.assertEqual(stream.backlog(), [])

    def test_a_message_the_phone_confirmed_is_marked_delivered(self):
        with Server() as s:
            token = s.pair()
            sent = s.call("POST", "/notifications/test", {}, token=token)[1]
            self.assertIsNone(sent["delivered"])
            with Stream(s, token, last_id=sent["id"]) as stream:
                stream.backlog()
            listed = s.call("GET", "/notifications?zone=UTC", token=token)[1]["notifications"]
            self.assertEqual([(m["id"], m["delivered"]) for m in listed], [(sent["id"], "2026-12-08T15:00:00.000Z")])

    def test_a_message_shown_over_a_live_stream_can_be_confirmed_at_once(self):
        with Server() as s:
            token = s.pair()
            with Stream(s, token) as stream:
                stream.backlog()
                sent = s.call("POST", "/notifications/test", {}, token=token)[1]
                shown = stream.message()
                self.assertEqual(s.call("POST", "/notifications/delivered", {"id": shown["id"]}, token=token)[0], 200)
            listed = s.call("GET", "/notifications", token=token)[1]["notifications"]
            self.assertEqual([(m["id"], m["delivered"]) for m in listed], [(sent["id"], "2026-12-08T15:00:00.000Z")])
            # Confirmed, so a phone that reconnects without saying where it got to isn't sent it again.
            with Stream(s, token) as stream:
                self.assertEqual(stream.backlog(), [])

    def test_a_message_that_expired_while_disconnected_is_dropped(self):
        with Server() as s:
            token = s.pair()
            s.call("POST", "/notifications/test", {}, token=token)
            s.clock.advance(hours=1, seconds=1)
            with Stream(s, token) as stream:
                self.assertEqual(stream.backlog(), [])

    def test_each_message_says_when_it_expires_so_the_phone_can_take_it_down(self):
        rules = Rules()
        with Server(start=MORNING, rules=[rules]) as s:
            token = s.pair()
            rules.proposals = [prompt("meal_prompt", "lunch"), prompt("walk", "walk")]
            with Stream(s, token) as stream:
                stream.backlog()
                s.coach.tick()
                shown = [stream.message(), stream.message()]
            # A meal prompt is worth an hour, a walk half an hour, from when it was sent (08:00).
            self.assertEqual([(m["kind"], m["expires"]) for m in shown],
                             [("meal_prompt", "2026-12-08T09:00:00.000Z"), ("walk", "2026-12-08T08:30:00.000Z")])

    def test_the_stream_sends_keepalives_while_quiet(self):
        with Server() as s:
            s.coach.heartbeat = 0.05
            token = s.pair()
            with Stream(s, token) as stream:
                stream.backlog()
                self.assertEqual(stream.next(), {"comment": "keepalive"})

    def test_the_stream_needs_the_app_token(self):
        with Server() as s:
            s.pair()
            with Stream(s, "made-up") as stream:
                self.assertEqual(stream.status, 401)


class CapTests(unittest.TestCase):
    def test_a_proposal_goes_out_once_however_many_ticks_propose_it(self):
        rules = Rules()
        with Server(start=MORNING, rules=[rules]) as s:
            token = s.pair()
            rules.proposals = [prompt("meal_prompt", "lunch")]
            with Stream(s, token) as stream:
                stream.backlog()
                s.coach.tick()
                s.clock.advance(minutes=5)
                s.coach.tick()
                self.assertEqual(stream.message()["title"], "Lunch time?")
            self.assertEqual(len(sent(s, token)), 1)

    def test_never_more_than_ten_a_day_and_the_cap_resets_the_next_day(self):
        rules = Rules()
        with Server(start=MORNING, rules=[rules]) as s:
            token = s.pair()
            for hour in range(14):
                rules.proposals = [prompt("meal_prompt", f"{s.clock.now:%d %H} #{n}", title=f"{hour}.{n}")
                                   for n in range(3)]
                s.coach.tick()
                s.clock.advance(hours=1)
            # 08:00 to 21:00 proposed 42; ten went out, the first ten.
            self.assertEqual(len(sent(s, token)), 10)
            self.assertEqual(sent(s, token)[-1], ("meal_prompt", "3.0"))
            s.clock.advance(hours=10)  # 08:00 the next day
            rules.proposals = [prompt("meal_prompt", "next day")]
            s.coach.tick()
            self.assertEqual(len(sent(s, token)), 1)

    def test_a_message_taken_down_or_replaced_keeps_its_place(self):
        # Expired (taken down by the phone at its lifetime), answered (withdrawn when the meal is logged) or replaced
        # by a newer one of its kind: it interrupted the user when it arrived, so its place isn't given back.
        rules = Rules()
        with Server(start=MORNING, rules=[rules]) as s:
            token = s.pair()
            rules.proposals = [prompt("meal_prompt", f"m{n}") for n in range(10)]
            s.coach.tick()
            s.clock.advance(hours=2)  # every one past its hour, so off the phone
            rules.proposals = [prompt("meal_prompt", "lunch")]
            s.coach.tick()
            self.assertEqual(len(sent(s, token)), 10)

    def test_test_messages_dont_count_against_the_cap(self):
        rules = Rules()
        with Server(start=MORNING, rules=[rules]) as s:
            token = s.pair()
            for _ in range(3):
                s.call("POST", "/notifications/test", {}, token=token)
            rules.proposals = [prompt("meal_prompt", f"m{n}") for n in range(12)]
            s.coach.tick()
            self.assertEqual(len(sent(s, token)), 13)

    def test_when_proposals_exceed_the_cap_higher_priority_wins(self):
        rules = Rules()
        with Server(start=MORNING, rules=[rules]) as s:
            token = s.pair()
            # Lowest priority first, so winning isn't just going first.
            rules.proposals = ([prompt("summary", f"s{n}", title="summary") for n in range(3)]
                               + [prompt("wind_down", f"d{n}", title="wind_down") for n in range(3)]
                               + [prompt("walk", f"w{n}", title="walk") for n in range(3)]
                               + [prompt("weigh_in", "weigh", title="weigh_in")]
                               + [prompt("meal_prompt", f"m{n}", title="meal_prompt") for n in range(3)])
            s.coach.tick()
            kinds = [kind for kind, _ in sent(s, token)]
            self.assertEqual(kinds, ["meal_prompt"] * 3 + ["weigh_in"] + ["walk"] * 3 + ["wind_down"] * 3)

    def test_the_day_follows_the_phones_zone(self):
        # 03:00 UTC on the 9th is still the 8th in Chicago: a day already at its cap there.
        rules = Rules()
        with Server(start=datetime(2026, 12, 8, 16, 0, tzinfo=timezone.utc), rules=[rules]) as s:
            token = s.pair()
            s.call("POST", "/samples", {"zone": "America/Chicago", "samples": []}, token=token)
            rules.proposals = [prompt("meal_prompt", f"m{n}") for n in range(10)]
            s.coach.tick()
            s.clock.advance(hours=11)
            rules.proposals = [prompt("meal_prompt", "late")]
            s.coach.tick()
            self.assertEqual(len(sent(s, token, zone="America/Chicago")), 10)
            s.clock.advance(hours=3)  # 00:00 in Chicago
            s.coach.tick()
            self.assertEqual(sent(s, token, zone="America/Chicago"), [("meal_prompt", "Lunch time?")])

    def test_a_rule_that_breaks_doesnt_fail_the_upload(self):
        def broken(state):
            raise ValueError("bug in a rule")
        with Server(start=MORNING, rules=[broken]) as s:
            token = s.pair()
            self.assertEqual(s.call("POST", "/samples", {"zone": "UTC", "samples": []}, token=token)[0], 200)

    def test_uploading_samples_runs_the_engine(self):
        rules = Rules()
        with Server(start=MORNING, rules=[rules]) as s:
            token = s.pair()
            rules.proposals = [prompt("meal_prompt", "lunch")]
            s.call("POST", "/samples", {"zone": "UTC", "samples": []}, token=token)
            self.assertEqual(len(sent(s, token)), 1)


class ToneTests(unittest.TestCase):
    """Every message is a plan for the next meal or action: never "stop eating", never shaming."""

    def send(self, *candidates):
        rules = Rules()
        with Server(start=MORNING, rules=[rules]) as s:
            token = s.pair()
            rules.proposals = list(candidates)
            s.coach.tick()
            return [(m["title"], m["body"]) for m in s.call("GET", "/notifications", token=token)[1]["notifications"]]

    def test_templated_text_with_banned_phrasing_is_not_sent(self):
        banned = [
            "Stop eating for today.",
            "Don’t eat anything else tonight.",  # a curly apostrophe
            "No more snacks today.",
            "You ate too much at lunch.",
            "You overate yesterday.",
            "Skip dinner to make up for it.",
            "Feeling guilty about that binge?",
            "You failed your budget today.",
            "That was a bad choice.",
            "You should be ashamed.",
        ]
        for n, text in enumerate(banned):
            with self.subTest(text):
                self.assertEqual(self.send(prompt("meal_prompt", f"k{n}", body=text)), [])

    def test_banned_phrasing_in_the_title_is_caught_too(self):
        self.assertEqual(self.send(prompt("walk", "w", title="Walk off that binge", body="10 minutes now?")), [])

    def test_phrasing_with_a_kinder_equivalent_is_rewritten(self):
        self.assertEqual(
            self.send(prompt("summary", "s", title="Yesterday", body="You went over budget after a cheat meal of junk food.")),
            [("Yesterday", "You went past today's budget after a meal of snacks.")],
        )

    def test_model_written_text_that_fails_falls_back_to_its_template(self):
        written = Candidate("summary", "morning", "Your morning", "Stop eating after 8 pm, you overate again.", "home",
                            fallback=("Your morning", "Here's yesterday at a glance. Next: breakfast with protein first."))
        self.assertEqual(self.send(written),
                         [("Your morning", "Here's yesterday at a glance. Next: breakfast with protein first.")])

    def test_model_written_text_that_passes_is_sent_as_written(self):
        written = Candidate("summary", "morning", "Your morning", "Steady night. Next: eggs and efo riro for breakfast.",
                            "home", fallback=("Your morning", "Here's yesterday at a glance."))
        self.assertEqual(self.send(written), [("Your morning", "Steady night. Next: eggs and efo riro for breakfast.")])

    def test_a_message_that_fails_doesnt_take_a_place_under_the_cap(self):
        rules = Rules()
        with Server(start=MORNING, rules=[rules]) as s:
            token = s.pair()
            rules.proposals = [prompt("meal_prompt", f"m{n}") for n in range(9)]
            s.coach.tick()
            rules.proposals = [prompt("meal_prompt", "bad", body="Stop eating now."), prompt("walk", "w", title="walk")]
            s.coach.tick()
            self.assertEqual(sent(s, token)[-1], ("walk", "walk"))

    def test_ordinary_food_words_pass(self):
        fine = "Fasting glucose looked steady. Next meal: protein and veg first, then the rice."
        self.assertEqual(self.send(prompt("summary", "s", title="Today", body=fine)), [("Today", fine)])



class PhoneNoticeTests(unittest.TestCase):
    """The glucose stall alert is posted by the phone itself (it must work with the server out of reach), but while
    the server can be reached it asks for a place under the day's cap first, and the place counts."""

    def ask(self, s, token, key, title="Glucose stopped reaching the coach", body="Tap to open Lingo."):
        return s.call("POST", "/notifications/phone", {"key": key, "title": title, "body": body}, token=token)

    def test_a_stall_alert_takes_a_place_under_the_cap(self):
        rules = Rules()
        with Server(start=MORNING, rules=[rules]) as s:
            token = s.pair()
            self.assertEqual(self.ask(s, token, "data_stall:2026-12-08T03:00:00Z:stalled"), (200, {"post": True, "title": "Glucose stopped reaching the coach", "body": "Tap to open Lingo."}))
            self.assertEqual(sent(s, token), [("data_stall", "Glucose stopped reaching the coach")])
            rules.proposals = [prompt("meal_prompt", f"m{n}") for n in range(12)]
            s.coach.tick()
            self.assertEqual(len(sent(s, token)), 10)

    def test_no_place_once_the_day_is_at_its_cap_and_one_again_the_next_day(self):
        rules = Rules()
        with Server(start=MORNING, rules=[rules]) as s:
            token = s.pair()
            rules.proposals = [prompt("meal_prompt", f"m{n}") for n in range(10)]
            s.coach.tick()
            self.assertEqual(self.ask(s, token, "data_stall:x:stalled"), (200, {"post": False}))
            self.assertEqual(len(sent(s, token)), 10)
            s.clock.advance(days=1)
            self.assertEqual(self.ask(s, token, "data_stall:x:stalled"), (200, {"post": True, "title": "Glucose stopped reaching the coach", "body": "Tap to open Lingo."}))

    def test_asking_again_for_the_same_alert_counts_it_once(self):
        with Server(start=MORNING) as s:
            token = s.pair()
            self.assertTrue(self.ask(s, token, "data_stall:x:stalled")[1]["post"])
            self.assertTrue(self.ask(s, token, "data_stall:x:stalled")[1]["post"])
            self.assertEqual(len(sent(s, token)), 1)

    def test_the_phone_shows_it_so_the_stream_never_sends_it(self):
        with Server(start=MORNING) as s:
            token = s.pair()
            with Stream(s, token) as stream:
                stream.backlog()
                self.ask(s, token, "data_stall:x:stalled")
                s.call("POST", "/notifications/test", {}, token=token)
                self.assertEqual(stream.message()["kind"], "test")
            with Stream(s, token) as stream:
                self.assertEqual([m["kind"] for m in stream.backlog()], ["test"])

    def test_the_phone_shows_the_text_as_the_tone_check_wrote_it(self):
        with Server(start=MORNING) as s:
            token = s.pair()
            answer = self.ask(s, token, "data_stall:x:stalled", body="No junk food data.")[1]
            self.assertEqual(answer, {"post": True, "title": "Glucose stopped reaching the coach", "body": "No snacks data."})

    def test_text_that_fails_the_tone_check_gets_no_place(self):
        with Server(start=MORNING) as s:
            token = s.pair()
            self.assertEqual(self.ask(s, token, "data_stall:x:stalled", body="Stop eating.")[1], {"post": False})
            self.assertEqual(sent(s, token), [])

    def test_glucose_back_takes_no_place(self):
        # The phone takes the stall alert down itself when glucose flows again; that housekeeping never costs a place.
        with Server(start=MORNING) as s:
            token = s.pair()
            self.assertEqual(self.ask(s, token, "data_stall:x:back", title="Glucose is back")[0], 400)
            self.assertEqual(sent(s, token), [])

    def test_only_stall_alerts_and_well_formed_ones(self):
        with Server(start=MORNING) as s:
            token = s.pair()
            self.assertEqual(self.ask(s, token, "meal_prompt:x")[0], 400)
            self.assertEqual(self.ask(s, token, "data_stall:x", title="")[0], 400)
            self.assertEqual(self.ask(s, token, "data_stall:" + "x" * 200)[0], 400)
            self.assertEqual(sent(s, token), [])


class KeptFor90DaysTests(unittest.TestCase):
    def test_notifications_are_deleted_after_90_days_and_a_reminder_still_open_isnt_sent_again(self):
        with Server(start=MORNING) as s:
            token = s.pair()
            s.coach.rules = [lambda state: [prompt("missed_meal", "missed_meal:x")]]
            s.coach.tick()
            s.coach.rules = [reminders]
            s.clock.advance(days=3)
            s.coach.circle(1).data.add("to_do", id="check", title="Check", body="Check", due_utc=utc_text(s.clock()))
            self.assertEqual([m["kind"] for m in s.coach.tick()], ["reminder"])
            on = lambda day: s.call("GET", f"/notifications?date={day}", token=token)[1]["notifications"]
            s.clock.advance(days=86, hours=23)
            s.coach.tick()
            self.assertEqual((len(on("2026-12-08")), len(on("2026-12-11"))), (1, 1))
            for _ in range(5):
                s.clock.advance(days=1)
                self.assertEqual(s.coach.tick(), [])
            self.assertEqual((on("2026-12-08"), on("2026-12-11")), ([], []))
            self.assertEqual(len(s.call("GET", "/reminders", token=token)[1]["reminders"]), 1)


if __name__ == "__main__":
    unittest.main()
