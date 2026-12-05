"""Tests for burstiness_check.py on synthetic strings only.

Run from this folder:  python -m unittest -v test_burstiness_check
"""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import burstiness_check as bc  # noqa: E402

SCRIPT = os.path.join(HERE, "burstiness_check.py")

FAMILY = "\U0001F468\u200d\U0001F469\u200d\U0001F467\u200d\U0001F466"
DASHY_RU = ("Мы запустили бота — и он заработал. Клиенты пишут — мы отвечаем. "
            "Отдел продаж доволен — цифры растут. Команда спокойна — рутины нет. "
            "Вот и весь секрет, который мы искали так долго и так упорно в этом году.")
EVEN_RU = " ".join(["Мы сделали новый отчёт для клиента вчера."] * 8)
VARIED_RU = ("Стоп. Мы целый квартал собирали данные по всем отделам компании, сверяли их с "
             "бухгалтерией, спорили о методике и переписывали отчёт четыре раза подряд. Зря. "
             "Потому что директор открыл только первую страницу, посмотрел на одну цифру выручки "
             "и закрыл файл через двадцать секунд после начала встречи. Обидно. Очень.")
CONCRETE_RU = ("В марте Сергей из Яндекса прислал отчёт на 40 страниц. Мы сократили его до 3 страниц "
               "за 2 часа с помощью Claude. Директор принял решение в тот же день. Экономия вышла "
               "около 120 тысяч рублей за квартал, и это без найма.")


class Tokens(unittest.TestCase):
    def test_words(self):
        self.assertEqual(len(bc.words("из-за")), 1)
        self.assertEqual(len(bc.words("state-of-the-art")), 1)
        self.assertEqual(len(bc.words("$18,000 и 50%")), 3)
        self.assertEqual(bc.words(" — "), [])

    def test_lang(self):
        self.assertEqual(bc.detect_lang("Москва — столица России."), "ru")
        self.assertEqual(bc.detect_lang("The photo shows a landscape."), "en")

    def test_sentences_keep_abbreviations(self):
        got = bc.split_sentences("Купили 3 тыс. штук, т.е. весь склад. Потом продали.")
        self.assertEqual(len(got), 2)


class Statuses(unittest.TestCase):
    def test_short_text_is_insufficient(self):
        a = bc.analyse("I wrote this myself.")
        self.assertEqual(a["status"], "INSUFFICIENT_TEXT")
        self.assertEqual(a["words"], 4)
        self.assertFalse(a["text_modified"])
        self.assertIsNone(a["burstiness_cv"])

    def test_single_dash_is_not_flagged(self):
        a = bc.analyse("Москва — столица России.")
        self.assertEqual(a["dash_overuse"], [])
        self.assertFalse(any("тире" in w.lower() for w in a["warnings"]))

    def test_dash_overuse_is_reported_not_fixed(self):
        a = bc.analyse(DASHY_RU)
        self.assertEqual(a["lang"], "ru")
        self.assertEqual(a["status"], "REVIEW")
        self.assertEqual(len(a["dash_overuse"]), 1)
        self.assertEqual(a["dash_overuse"][0]["dashes"], 4)
        self.assertNotIn("Мы запустили бота, и он заработал", json.dumps(a, ensure_ascii=False))

    def test_bands(self):
        self.assertEqual(bc.analyse(EVEN_RU)["burstiness_band"], "even")
        varied = bc.analyse(VARIED_RU)
        self.assertEqual(varied["burstiness_band"], "varied")
        self.assertNotEqual(varied["status"], "INSUFFICIENT_TEXT")

    def test_concrete_text_can_be_ok(self):
        a = bc.analyse(CONCRETE_RU)
        self.assertGreaterEqual(a["concrete_markers"], 5)
        self.assertGreater(a["concrete_per_100"], 1.0)

    def test_no_replacement_vocabulary(self):
        dump = json.dumps(bc.analyse("The photo shows a landscape and a safety harness."),
                          ensure_ascii=False).lower()
        self.assertNotIn("market", dump)
        self.assertNotRegex(dump, r"\buse\b")

    def test_structural_figures_ru_en(self):
        ru = bc.analyse("Это не просто бот, а целая команда. Давайте разберёмся, как он работает. "
                        "В этой статье я расскажу всё по шагам и покажу 3 примера из практики. "
                        "Важно отметить, что запуск занял 2 дня и стоил 15 тысяч рублей.")
        ids = {s["id"] for s in ru["structural"]}
        self.assertIn("negative-parallelism", ids)
        self.assertIn("lead-in", ids)
        en = bc.analyse("In today's fast-paced world every team needs a plan. It's not just a tool, "
                        "it's a mindset. We tested it with 12 clients in March and kept 9 of them. "
                        "What do you think? Tag someone who needs this before Friday.", lang="en")
        ids = {s["id"] for s in en["structural"]}
        self.assertTrue({"lead-in", "negative-parallelism", "engagement-closer"} <= ids, ids)
        for s in en["structural"]:
            self.assertNotRegex(s["hint"].lower(), r"->|→|=>")


class Invisible(unittest.TestCase):
    def test_family_emoji_is_clean(self):
        self.assertEqual(bc.analyse(f"Семья {FAMILY} на даче.")["invisible"]["total"], 0)

    def test_tag_and_zero_width_are_counted(self):
        inv = bc.analyse("Текст\U000E0001 с меткой и \u200bещё одной.")["invisible"]
        self.assertGreaterEqual(inv["total"], 2)
        self.assertGreaterEqual(inv["kinds"].get("tag-watermark", 0), 1)
        self.assertGreaterEqual(inv["kinds"].get("zero-width", 0), 1)

    def test_bidi_and_soft_hyphen(self):
        inv = bc.analyse("Текст‮ наоборот и пере\xadнос.")["invisible"]
        self.assertEqual(inv["kinds"].get("bidi-control"), 1)
        self.assertEqual(inv["kinds"].get("soft-hyphen"), 1)


class Cli(unittest.TestCase):
    def run_main(self, args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = bc.main(args)
        return code, out.getvalue(), err.getvalue()

    def write(self, folder, name, text):
        path = os.path.join(folder, name)
        with open(path, "wb") as fh:
            fh.write(text.encode("utf-8"))
        return path

    def test_exit_codes(self):
        with tempfile.TemporaryDirectory() as d:
            short = self.write(d, "short.txt", "I wrote this myself.")
            dashy = self.write(d, "dashy.txt", DASHY_RU)
            for extra in ([], ["--strict"], ["--json"], ["--json", "--strict"]):
                code, out, _ = self.run_main([short, *extra])
                self.assertEqual(code, 0, extra)
                self.assertIn("INSUFFICIENT_TEXT", out)
            self.assertEqual(self.run_main([dashy])[0], 0)
            self.assertEqual(self.run_main([dashy, "--strict"])[0], 1)
            self.assertEqual(self.run_main([dashy, "--json", "--strict"])[0], 1)
            self.assertEqual(self.run_main([os.path.join(d, "missing.txt")])[0], 2)
            self.assertEqual(self.run_main([d])[0], 2)
            latin1 = os.path.join(d, "latin1.txt")
            with open(latin1, "wb") as fh:
                fh.write(b"caf\xe9 au lait\n")
            self.assertEqual(self.run_main([latin1])[0], 2)

    def test_file_is_left_untouched(self):
        with tempfile.TemporaryDirectory() as d:
            path = self.write(d, "moscow.txt", "Москва — столица России.\n")
            with open(path, "rb") as fh:
                before = fh.read()
            code, out, err = self.run_main([path, "--json"])
            self.assertEqual(code, 0)
            self.assertNotIn("Москва, столица", out + err)
            with open(path, "rb") as fh:
                self.assertEqual(fh.read(), before)

    def test_help_has_no_rewrite_mode(self):
        out = io.StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit) as ctx:
            bc.main(["--help"])
        self.assertEqual(ctx.exception.code, 0)
        for flag in ("--fix", "--out", "--write", "--in-place", "--humanize"):
            self.assertNotIn(flag, out.getvalue())

    def test_stdin_as_script(self):
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        proc = subprocess.run([sys.executable, SCRIPT, "-", "--json"],
                              input=DASHY_RU.encode("utf-8"), capture_output=True, env=env)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(json.loads(proc.stdout.decode("utf-8"))["status"], "REVIEW")


if __name__ == "__main__":
    unittest.main()
