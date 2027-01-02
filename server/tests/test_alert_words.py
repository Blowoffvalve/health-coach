"""What is said about answering an alert (#381), without a page, a server or a database."""
import unittest
from datetime import datetime

from coach import alert_words
from coach.alert_kinds import ANSWERS, CANT, CHECK, FINE, HIGH, MISSED, NOT_TAKEN, NOT_UP, OFFLINE, TAKEN, UP
from coach.local_time import Apart

AT = datetime(2026, 12, 1, 21, 5)
YOU, TAYO = ({"you": you, "name": "Tayo", "since": "2026-12-01T21:05:00+00:00", "since_said": "9:05 pm"} for you in (True, False))


class AlertWords(unittest.TestCase):
    def test_each_answer_to_each_kind_has_its_button(self):
        self.assertEqual({kind: [alert_words.button(kind, answer, "Mum") for answer in answers] for kind, answers in ANSWERS.items()}, {
            MISSED: ["I’ll check on the medicine", "They took it", "They didn’t take it", "I can’t check after all"],
            NOT_UP: ["I’ll check if Mum is up", "Mum is up now", "I can’t check after all"],
            HIGH: ["I’ll check on Mum", "Mum is all right", "I can’t check after all"],
            OFFLINE: ["I’ll reach out to Mum", "Mum is all right", "I can’t after all"]})

    def test_who_is_checking(self):
        for kind in (MISSED, NOT_UP, HIGH):
            with self.subTest(kind):
                self.assertEqual([alert_words.checking(kind, "Mum", by) for by in (None, YOU, TAYO)], [
                    "Nobody is checking yet.", "You’re checking on this. The others can see that.",
                    "Tayo is checking, since 9:05 pm. You’ll be told how it went."])
        self.assertEqual(alert_words.someone_checking("Tayo", "Mum"), "Tayo is checking on Mum")

    def test_who_is_reaching_out_while_the_phone_is_offline(self):
        self.assertEqual([alert_words.checking(OFFLINE, "Mum", by) for by in (None, YOU, TAYO)], [
            "Nobody is reaching out yet.", "You’re reaching out to Mum. The others can see that.",
            "Tayo is reaching out to Mum, since 9:05 pm. You’ll be told how it went."])

    def test_how_it_went_for_the_others(self):
        said = lambda kind, answer: alert_words.outcome(kind, answer, "Tayo", "Mum", "today")
        self.assertEqual(said(NOT_UP, UP), "Tayo said today that Mum was up.")
        self.assertEqual(said(HIGH, FINE), "Tayo checked on Mum about the very high blood pressure, and says they’re all right.")
        self.assertEqual(said(OFFLINE, FINE), "Tayo reached out to Mum, and says they’re all right.")
        self.assertEqual(said(MISSED, TAKEN), "Tayo checked on Mum: the medicine was taken.")
        self.assertEqual(said(MISSED, NOT_TAKEN), "Tayo checked on Mum: the medicine wasn’t taken.")

    def test_it_ended_by_itself(self):
        self.assertEqual(alert_words.owner_answered("Mum"), "Mum has answered: the medicine was taken.")
        self.assertEqual(alert_words.owner_was_up("Mum", AT, "today"), "Mum was up at 9:05 pm today.")

    def test_there_is_none_any_more(self):
        self.assertEqual(alert_words.none_open(NOT_UP, "Mum"), "Mum is up, or someone has checked")
        for kind in (MISSED, HIGH, OFFLINE):
            self.assertEqual(alert_words.none_open(kind, "Mum"), "No alerts about Mum")

    def test_the_time_says_where_it_is_only_if_the_readers_differs(self):
        self.assertEqual(alert_words.since(AT, "Mum", is_same=True), "9:05 pm")
        self.assertEqual(alert_words.since(AT, "Mum", is_same=False), "9:05 pm where Mum is")
        self.assertEqual(alert_words.asleep("Mum", 7 * 60 + 2), "Mum is usually asleep until about 7 am.")
        self.assertIsNone(Apart(is_same=True, is_other_day=False, there=AT).whose_times("Mum"))
        self.assertEqual(Apart(is_same=False, is_other_day=False, there=AT).whose_times("Mum"), "Days and times are where Mum is.")

    def test_a_name_is_as_it_was_typed(self):
        """Escaping it is for whoever puts it in HTML."""
        self.assertEqual(alert_words.button(NOT_UP, CHECK, "Ma & <Co>"), "I’ll check if Ma & <Co> is up")
        self.assertEqual(alert_words.button(HIGH, CANT, "Ma & <Co>"), "I can’t check after all")


if __name__ == "__main__":
    unittest.main()
