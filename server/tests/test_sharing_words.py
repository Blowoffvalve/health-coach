"""What is said about who can see the data, and a recent change as the list has it (#378), without a page, a server or a database."""
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from coach import changes, sharing_words
from coach.reader import Reader

OWNER, CAREGIVER = Reader("Folake", is_owner=True), Reader("Mum", is_owner=False)


class WhoSeesIt(unittest.TestCase):
    def test_whose_data_it_is_depends_on_who_reads_it(self):
        self.assertEqual(sharing_words.seen_by(CAREGIVER), "The people who can see Mum’s health data")
        self.assertEqual(sharing_words.seen_by(OWNER), "The people who can see your health data")

    def test_what_each_can_do(self):
        self.assertEqual([sharing_words.may(can) for can in (True, False)],
                         ["Can see it, and can change reminders and medicines", "Can see it"])
        self.assertEqual([sharing_words.may_change(can) for can in (True, False)],
                         ["Can change your reminders and medicines", "Can’t change anything"])

    def test_a_caregiver_is_you_in_their_own_list(self):
        self.assertEqual([sharing_words.called("Sade", is_you) for is_you in (True, False)], ["You", "Sade"])

    def test_what_time_it_is_for_someone(self):
        self.assertEqual(sharing_words.time_for("Sade", "2:10 pm"), "It’s 2:10 pm for Sade now")

    def test_who_is_left(self):
        self.assertEqual(sharing_words.still_see(["Sade", "Femi"]), "Sade and Femi still can.")
        self.assertEqual(sharing_words.still_see([]), "Nobody can see it now. Nobody is told if you don’t answer a medicine reminder.")


class LettingSomeoneIn(unittest.TestCase):
    def test_inviting(self):
        self.assertEqual(sharing_words.can_they_change("Femi"), "Can Femi change your reminders and medicines?")
        self.assertEqual([sharing_words.would("Femi", can) for can in (False, True)],
                         ["Femi can only see your health data", "Femi can also change reminders and medicines"])
        self.assertEqual(sharing_words.send_to("Femi"), "Send the invitation to Femi")
        self.assertEqual(sharing_words.not_yet("Femi"), "Femi can’t see anything yet. When Femi joins, your phone will ask you to allow it.")

    def test_being_invited_and_waiting(self):
        self.assertEqual(sharing_words.invited("Folake"), "Folake has invited you")
        self.assertEqual(sharing_words.wants_to_share("Folake"), "Folake wants to share their health data with you. They will be asked to"
                                                                 " allow it after you join.")
        self.assertEqual(sharing_words.waiting_for(["Folake", "Bola"]), "Waiting for Folake and Bola")
        self.assertEqual(sharing_words.asks_them("Folake"), "Folake’s phone is asking them to allow you. You can’t see anything until they do.")

    def test_who_used_the_invitation(self):
        self.assertEqual(sharing_words.let_in("Femi"), "Let Femi see your health data?")
        self.assertEqual(sharing_words.who_it_is("Femi", False, ("Femi", "Femi Ade"), was_stopped=False), [
            "Femi has joined with the link you sent.", "They gave their name as “Femi Ade”.",
            "If you didn’t send a link to Femi, tap “Don’t allow”."])

    def test_someone_known_who_used_anothers_invitation(self):
        self.assertEqual(sharing_words.who_it_is("Sade", True, ("Bisi", "Bisi A"), was_stopped=True), [
            "Sade has joined with the link you sent to Bisi.", "They gave their name as “Bisi A”.",
            "You stopped sharing with Sade before, or didn’t allow it.", "If you didn’t send a link to Sade, tap “Don’t allow”.",
            "Sade could also change your reminders and medicines."])

    def test_someone_added_again_without_an_invitation(self):
        self.assertEqual(sharing_words.who_it_is("Sade", False, None, was_stopped=True), [
            "You stopped sharing with Sade before. They have been added again, but can’t see anything unless you allow it."])

    def test_the_longest_name_is_in_the_reason(self):
        self.assertEqual(sharing_words.name_needed(60), "Your name is needed, at most 60 characters")
        self.assertEqual(sharing_words.alias_needed(60), "What to call them is needed, at most 60 characters")


class Ending(unittest.TestCase):
    def test_stopping_says_who_is_told(self):
        self.assertEqual(sharing_words.stop_sharing("Femi"), "Stop sharing with Femi")
        self.assertEqual(sharing_words.stopping("Femi", has_others=True), [
            "Femi stops seeing your health data straight away.", "Femi and the others are told it ended, but not that it was you.",
            "Your reminders carry on."])
        self.assertEqual(sharing_words.stopping("Femi", has_others=False)[1], "Femi is told it ended, but not that it was you.")

    def test_stopped(self):
        self.assertEqual(sharing_words.stopped("Femi"), "Femi can’t see your health data any more")
        self.assertEqual(sharing_words.back_if_allowed("Femi"), "Femi can only come back if you allow it.")

    def test_leaving(self):
        self.assertEqual(sharing_words.leave(CAREGIVER), "Leave: stop seeing Mum’s data")
        self.assertEqual(sharing_words.stop_seeing(CAREGIVER), "Stop seeing Mum’s data?")
        self.assertEqual(sharing_words.leaving(CAREGIVER, [], has_alerts=False, is_last_to_change=False), [
            "You stop seeing Mum’s health data straight away.", "Mum is told that your access ended."])

    def test_leaving_as_the_last_who_can_change_things(self):
        self.assertEqual(sharing_words.leaving(CAREGIVER, ["Femi"], has_alerts=True, is_last_to_change=True), [
            "You stop seeing Mum’s health data straight away.", "You won’t get alerts about Mum any more.",
            "Mum and Femi are told that your access ended.",
            "You’re the only one besides Mum who can change the reminders and medicines. Agree with them who takes over."])

    def test_a_name_is_as_it_was_typed(self):
        """Escaping it is for whoever puts it in HTML."""
        self.assertEqual(sharing_words.stop_seeing(Reader("Ma & <Co>", is_owner=False)), "Stop seeing Ma & <Co>’s data?")


class RecentChanges(unittest.TestCase):
    NOW = datetime(2026, 12, 8, 9, 0, tzinfo=ZoneInfo("America/Chicago"))

    def line(self, whose, by_you=False, by_owner=False, **change):
        return changes.line({"time": "2026-12-08T02:30:00.000Z", "by": "Sade", "by_you": by_you, "by_owner": by_owner, **change}, whose, self.NOW)

    def test_who_did_what_and_when_on_the_owners_clock(self):
        walks = {"setting": "walk_times", "old": ["12:00"], "new": ["13:00"]}
        under = "1 pm, was 12 pm. Yesterday, 8:30 pm"
        self.assertEqual(self.line("your", **walks), ("Sade changed your walk times", under))
        self.assertEqual(self.line("Mum’s", by_you=True, **walks), ("You changed Mum’s walk times", under))

    def test_without_values_there_is_only_when(self):
        self.assertEqual(self.line("Mum’s", setting="conditions", old=None, new=None), ("Sade changed Mum’s conditions", "Yesterday, 8:30 pm"))

    def test_whose_times_they_are(self):
        self.assertEqual(changes.times_are("Mum"), "Times are where Mum is.")


if __name__ == "__main__":
    unittest.main()
