import re
from pathlib import Path

from odoo.tests import TransactionCase, tagged
from odoo.tools.translate import CodeTranslations

I18N = Path(__file__).resolve().parents[1] / "i18n"


@tagged("post_install", "-at_install")
class TestTranslations(TransactionCase):
    """Python strings are translated at run time only when their .po entry
    is marked "odoo-python" (the "Mark as done" dialog title was shown in
    English because the marker was missing)."""

    def test_python_strings_are_marked_for_run_time_translation(self):
        for name in ("credit_card_management.pot", "es.po", "es_AR.po"):
            for block in (I18N / name).read_text(encoding="utf-8").split("\n\n"):
                if re.search(r"^#: code:addons/\S+\.py:", block, re.M):
                    self.assertIn("#. odoo-python", block, "%s: %s" % (name, block.splitlines()[-2]))

    def test_close_dialog_title_in_spanish(self):
        translations = CodeTranslations().get_python_translations("credit_card_management", "es_AR")
        self.assertEqual(translations.get("Mark as done"), "Marcar como terminado")
