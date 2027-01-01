"""The look of the server's pages (#275, #277): the stylesheet has the colours of the spec and no others, as the app's `ThemeTest.kt` checks there,
and a problem has a sign. Which buttons are filled red is checked with their pages (`test_access.py`, `test_admin_page.py`), and that no card
is inside another on every page a test opens (`harness.Page`)."""
import re
import unittest

from coach import web
from tests.harness import Panels

# In light and in dark.
COLOURS = {"back": ("#f0f1f3", "#0f1012"), "panel": ("#fff", "#1d1e21"), "ink": ("#111", "#f3f3ef"), "soft": ("#4d4d49", "#b9b9b2"),
           "hair": ("#dcdee2", "#36383d"), "fill": ("#e6e8eb", "#2b2d31"), "main": ("#0b4fc4", "#9dc0ff"), "onmain": ("#fff", "#071d49"),
           "stop": ("#9c1c12", "#ffb3a9")}


def rule(selector: str) -> str:
    """What the stylesheet says first for exactly this selector."""
    return re.search(rf"(?:^|\}}){re.escape(selector)}\{{([^}}]*)\}}", web.STYLE, re.M)[1]


class LookTests(unittest.TestCase):
    def test_each_colour_is_the_one_of_the_spec(self):
        self.assertEqual(dict((name, (light, dark)) for name, light, dark in re.findall(r"--(\w+):light-dark\((#\w+),(#\w+)\)", web.STYLE)), COLOURS)

    def test_no_rule_has_a_colour_of_its_own_but_for_the_paper(self):
        rules = re.sub(r"light-dark\([^)]*\)", "", web.STYLE)
        self.assertEqual(re.findall(r"#[0-9a-f]{3,8}\b|rgba?\(|hsla?\(", rules), ["#fff"])

    def test_every_colour_that_is_used_is_there(self):
        self.assertEqual(set(re.findall(r"var\(--(\w+)\)", web.STYLE)) - {"in"}, set(COLOURS))

    def test_text_is_as_large_as_the_spec_says(self):
        """18 for text, 28 for a title, 16 for small print and 34 for a large number, in the browser's own unit so that it grows."""
        size = lambda selector: float(re.search(r"font-size:([\d.]+)em", rule(selector))[1]) * 18
        self.assertIn("font:1.125rem/1.4", rule("body"))
        self.assertEqual([round(size(s)) for s in ("h1", "small", ".tile b", "h2")], [28, 16, 34, 20])

    def test_each_subject_is_a_card_on_the_page(self):
        self.assertIn("background:var(--back)", rule("body"))
        self.assertIn("background:var(--panel)", rule(".card,.rows,.tile,.bars,table,main>svg"))

    def test_a_card_inside_another_is_found(self):
        self.assertEqual(Panels(web._card(web._p("One"), web._card("Two"))).nested, ["card in card"])
        self.assertEqual(Panels(web._card(web._box("One")) + web._rows(web._row("Two"))).nested, [])

    def test_a_box_on_a_card_has_another_colour_than_the_card(self):
        self.assertIn("background:var(--fill)", rule(".box"))

    def test_what_stops_something_is_red_and_the_last_step_is_filled(self):
        self.assertEqual(rule(".b.xx"), "background:var(--stop);border-color:var(--stop)")
        self.assertEqual(rule(".b.x"), "background:none;border-color:var(--stop);color:var(--stop)")

    def test_charts_are_drawn_in_the_accent_colour(self):
        self.assertEqual(rule("svg .mark"), "fill:var(--main)")
        self.assertIn("stroke:var(--main)", rule("svg .trend"))

    def test_paper_is_white_in_the_dark_too(self):
        printed = web.STYLE[web.STYLE.index("@media print"):]
        self.assertIn(":root{color-scheme:light;--back:#fff", printed)

    def test_a_problem_has_a_sign_and_words(self):
        for html in (web._p("It isn’t saved.", "bad"), web._row("Notifications are off", bad=True)):
            self.assertRegex(html, r'class="bad"><svg class="i"[^>]* aria-hidden="true">.*</svg>\w')
        self.assertNotIn("<svg", web._p("Saved.") + web._row("Steps"))


if __name__ == "__main__":
    unittest.main()
