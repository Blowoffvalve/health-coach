"""What is said about features, conditions, measurements and Home (#379), without a page, a server or a database."""
import unittest

from coach import feature_words as words
from coach import schema, suggest
from coach.reader import Reader
from coach.suggest import GLUCOSE_SENSOR, feature

OWNER, CAREGIVER = Reader("Folake", is_owner=True), Reader("Mum", is_owner=False)


class FeatureWords(unittest.TestCase):
    def test_who_reads_it_decides_whose_it_is(self):
        for said, own, theirs in (
                (words.whose_features, "Your features", "Features for Mum"),
                (words.sensor_is_sending, "Your glucose sensor is sending data", "Mum’s glucose sensor is sending data"),
                (words.ask_conditions, "Do any of these apply to you?", "Do any of these apply to Mum?"),
                (words.who_sees_conditions, "Only people who can see your data can see these.", "Only people who can see Mum’s data can see these."),
                (words.whose_measurements, "Your measurements", "Mum’s measurements"),
                (words.whose_home, "Your Home", "Mum’s Home"),
                (words.what_home_is, "The first screen of the app on your phone.", "The first screen of the app on Mum’s phone.")):
            with self.subTest(own):
                self.assertEqual((said(OWNER), said(CAREGIVER)), (own, theirs))

    def test_sleep_and_heart_rate_are_named_only_with_a_watch(self):
        self.assertEqual(words.always_on(True), "Always on: steps, sleep, heart rate and reminders.")
        self.assertEqual(words.always_on(False), "Always on: steps and reminders.")

    def test_a_condition_is_asked_of_the_owner_or_about_them(self):
        self.assertEqual(words.condition("stroke", OWNER), "You’ve had a stroke")
        self.assertEqual(words.condition("stroke", CAREGIVER), "Has had a stroke")
        self.assertEqual({words.condition("afib", reader) for reader in (OWNER, CAREGIVER)}, {"AFib (irregular heartbeat)"})

    def test_everything_there_is_has_words(self):
        self.assertEqual(tuple(words.CONDITIONS), suggest.CONDITIONS)
        self.assertEqual(words.REASONS.keys(), {*suggest.CONDITIONS, GLUCOSE_SENSOR})
        self.assertEqual(tuple(words.HOMES), schema.HOMES)


class Suggested(unittest.TestCase):
    def said(self, module, *true, is_on=False, answered=()):
        return words.suggested(feature(module, is_on, frozenset(true), frozenset(answered)))

    def test_it_names_every_reason(self):
        self.assertEqual(self.said("weigh_in", "stroke"), "Suggested: stroke")
        self.assertEqual(self.said("weigh_in", "weight_goal", "diabetes", "stroke"), "Suggested: stroke, diabetes and losing weight")
        self.assertEqual(self.said("glucose", GLUCOSE_SENSOR), "Suggested: a glucose sensor is sending data")

    def test_nothing_without_a_reason_or_once_it_was_turned_down(self):
        self.assertEqual(self.said("walk", "stroke"), "")
        self.assertEqual(self.said("sleep", "sleep_apnea", answered=["sleep_apnea"]), "")

    def test_one_that_is_on_still_says_why(self):
        self.assertEqual(self.said("sleep", "sleep_apnea", is_on=True, answered=["sleep_apnea"]), "Suggested: sleep apnea")


class Measurements(unittest.TestCase):
    def test_to_one_decimal_and_only_if_it_has_one(self):
        self.assertEqual([words.measured(n) for n in (170.18, 165.0, 70.306817, None)], ["170.2", "165", "70.3", ""])

    def test_why_one_is_refused(self):
        self.assertEqual(words.wrong_measurement("height_cm", "height_cm must be a number from 120 to 230"), "Height in cm must be a number from 120 to 230.")
        self.assertEqual(words.wrong_measurement("birth_year", "birth_year must be a whole number from 1917 to 2009"),
                         "Year of birth must be a whole number from 1917 to 2009.")
        self.assertEqual(words.wrong_measurement("sex", "sex must be male or female"), "Choose a sex.")


class Home(unittest.TestCase):
    def test_each_is_named_and_described(self):
        self.assertEqual([(words.home_name(home), says) for home, says in words.HOMES.items()],
                         [("Simple", "Reminders and big buttons"), ("Full", "Everything on one screen")])
        self.assertEqual(words.home_now("full"), "Full. The app’s first screen")


class Names(unittest.TestCase):
    def test_a_name_is_as_it_was_typed(self):
        """Escaping it is for whoever puts it in HTML."""
        self.assertEqual(words.whose_home(Reader("Ma & <Co>", is_owner=False)), "Ma & <Co>’s Home")


if __name__ == "__main__":
    unittest.main()
