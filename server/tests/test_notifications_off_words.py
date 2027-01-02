"""What caregivers are told while notifications are off on the owner's phone (#377), without a page, a server or a database."""
import unittest

from coach import notifications_off_words as words


class NotificationsOffWords(unittest.TestCase):
    def test_the_line_and_the_card_name_the_owner(self):
        self.assertEqual(words.are_off("Mum"), "Notifications are off on Mum’s phone")
        self.assertEqual(words.cant_show("Mum"), "Reminders can’t show on Mum’s phone")
        self.assertEqual(words.what_to_do("Mum"), "Notifications are turned off. Ask Mum to open the app. It shows how to turn them on.")

    def test_a_summary_ends_with_it_in_one_line(self):
        self.assertEqual(words.in_summary("Mum"), "Reminders can’t show on Mum’s phone. Notifications are turned off.")

    def test_an_alert_counts_the_reminders(self):
        said = "Notifications are turned off on Mum’s phone, so Mum may not have seen the "
        self.assertEqual([words.in_alert("Mum", n) for n in (1, 2)], [f"{said}reminder.", f"{said}reminders."])

    def test_a_name_is_as_it_was_typed(self):
        """Escaping it is for whoever puts it in HTML."""
        self.assertEqual(words.are_off("Ma & <Co>"), "Notifications are off on Ma & <Co>’s phone")


if __name__ == "__main__":
    unittest.main()
