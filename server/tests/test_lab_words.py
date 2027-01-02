"""What is said about lab reports (#374), without a page, a server or a database."""
import unittest
from datetime import date

from coach import lab_words
from coach.reader import Reader

OWNER, CAREGIVER = Reader("Folake", is_owner=True), Reader("Mum", is_owner=False)
TESTED = date(2026, 12, 1)


class LabWords(unittest.TestCase):
    def test_whose_they_are_depends_on_who_reads_it(self):
        self.assertEqual(lab_words.whose(OWNER), "My lab reports")
        self.assertEqual(lab_words.whose(CAREGIVER), "Mum’s lab reports")

    def test_a_report_is_its_day_and_how_many_pages_it_has(self):
        self.assertEqual(lab_words.tested(TESTED), "1 December 2026")
        self.assertEqual([lab_words.pages(n) for n in (1, 2)], ["1 page", "2 pages"])
        self.assertEqual(lab_words.test_on(TESTED), "Test on 1 December 2026")

    def test_the_latest_or_that_there_is_none(self):
        self.assertEqual(lab_words.latest(TESTED), "Latest: 1 December 2026")
        self.assertEqual(lab_words.latest(None), "None yet")

    def test_removing_says_what_goes_and_who_wont_see_it(self):
        self.assertEqual(lab_words.removing(OWNER, 1), "The picture is deleted. Backup copies are gone about 7 days later."
                                                       " The people you share with won’t see it any more either.")
        self.assertEqual(lab_words.removing(CAREGIVER, 3), "Its 3 pictures are deleted. Backup copies are gone about 7 days later."
                                                           " Mum and the others won’t see it any more either.")

    def test_a_limit_is_named_in_the_reason(self):
        self.assertEqual(lab_words.too_many_reports(100), "There can be at most 100 lab reports.")
        self.assertEqual(lab_words.too_many_pages(20), "A lab report can have at most 20 pages.")

    def test_a_name_is_as_it_was_typed(self):
        """Escaping it is for whoever puts it in HTML."""
        self.assertEqual(lab_words.whose(Reader("Ma & <Co>", is_owner=False)), "Ma & <Co>’s lab reports")


if __name__ == "__main__":
    unittest.main()
