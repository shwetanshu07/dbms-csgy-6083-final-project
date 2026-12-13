"""Site-wide UI rules that every template and script must follow (docs/07).

These fail the build (make test, CI) when someone adds:
- the browser's own dialogs or pop-up windows: window.confirm/alert/prompt, window.open.
  Chrome can block them per site ("prevent this page from creating additional dialogs")
  and pop-up blockers stop window.open, so a confirmation could silently never appear.
  Ask with <button data-confirm="..."> instead: care.js shows the page's own box
  (#confirm-dialog in base.html).
- inline styles or <style> blocks: only static/css/care.css classes.
- a {# ... #} comment spread over several lines: Django only strips one-line {# #}
  comments, so the rest is printed on the page. Use {% comment %} ... {% endcomment %}.
"""

import re

from django.conf import settings
from django.test import SimpleTestCase, TestCase

TEMPLATES = settings.BASE_DIR / "templates"
STATIC = settings.BASE_DIR / "static"

BROWSER_DIALOG = re.compile(r"\b(?:window\s*\.\s*)?(?:confirm|alert|prompt)\s*\(|\bwindow\s*\.\s*open\s*\(")
INLINE_STYLE = re.compile(r"<style\b|\sstyle\s*=", re.IGNORECASE)
INLINE_HANDLER = re.compile(r"\son(?:click|submit|load|change)\s*=", re.IGNORECASE)


def _files():
    yield from sorted(TEMPLATES.rglob("*.html"))
    yield from sorted(STATIC.rglob("*.js"))


def _offences(pattern: re.Pattern) -> list[str]:
    found = []
    for path in _files():
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            code = line.split("//", 1)[0] if path.suffix == ".js" else line  # ignore JS comments
            if pattern.search(code):
                found.append(f"{path.relative_to(settings.BASE_DIR)}:{number}: {line.strip()}")
    return found


class SourceRuleTests(SimpleTestCase):
    def test_no_browser_dialogs_or_popup_windows(self):
        self.assertEqual(
            _offences(BROWSER_DIALOG),
            [],
            "Use <button data-confirm=\"...\"> (the page's own confirmation box), never "
            "confirm/alert/prompt or window.open.",
        )

    def test_no_inline_styles_or_handlers(self):
        self.assertEqual(_offences(INLINE_STYLE), [], "Use static/css/care.css classes (docs/07).")
        self.assertEqual(_offences(INLINE_HANDLER), [], "Put behavior in static/js/care.js.")

    def test_template_comments_on_one_line(self):
        unclosed = [
            f"{path.relative_to(settings.BASE_DIR)}:{number}"
            for path in sorted(TEMPLATES.rglob("*.html"))
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1)
            if "{#" in line and "#}" not in line.split("{#", 1)[1]
        ]
        self.assertEqual(unclosed, [], "Multi-line comments need {% comment %} ... {% endcomment %}.")


class ConfirmBoxTests(TestCase):
    def test_every_page_carries_the_confirmation_box(self):
        page = self.client.get("/accounts/login/")
        self.assertContains(page, '<dialog class="confirm" id="confirm-dialog"')
        self.assertContains(page, "data-confirm-ok")
