import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "plugin" / "skills"
sys.path.insert(0, str(SKILLS / "bp-log" / "scripts"))
import languages  # noqa: E402

REPORT = SKILLS / "bp-report" / "scripts" / "report.py"
EXAMPLE = ROOT / "examples" / "synthetic.csv"


class LanguageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict(os.environ, PRESSURE_DIARY_CONFIG_DIR=str(self.root / "preferences"))
        env.start()
        self.addCleanup(env.stop)

    def cli(self, program, *args, raw="", success=True):
        result = subprocess.run(
            [sys.executable, "-B", program, *args],
            input=raw,
            capture_output=True,
            text=True,
            timeout=40,
        )
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)
        return result

    def test_initial_question_and_reuse(self):
        self.assertTrue(languages.status()["question"])
        with (
            patch("sys.stdin", io.StringIO("English, de en\n")) as stdin,
            redirect_stderr(io.StringIO()) as err,
        ):
            stdin.isatty = lambda: True
            self.assertEqual(languages.resolve(), ["en", "de"])
            self.assertIn("Which language", err.getvalue())
        self.assertEqual(self.cli(languages.__file__, "status")["languages"], ["en", "de"])
        self.assertEqual(languages.resolve(["ru"]), ["ru"])
        self.assertEqual(languages.resolve(), ["en", "de"])
        self.assertIsNone(languages.status()["question"])
        self.assertEqual(self.cli(languages.__file__, "set", "bg")["languages"], ["bg"])
        self.assertTrue(self.cli(languages.__file__, "reset")["question"])

    def test_noninteractive_first_run_never_opens_diary(self):
        result = self.cli(
            REPORT, self.root / "absent.csv", "--out", self.root / "out", success=False
        )
        self.assertEqual(result.returncode, 3)
        self.assertEqual(json.loads(result.stderr)["error"], "language_required")
        self.assertFalse((self.root / "out").exists())
        self.assertFalse(languages.config_dir().exists())

    def test_custom_locale_install_and_report(self):
        labels = self.cli(languages.__file__, "template")
        labels.update(
            {
                "Blood pressure": "Pressão arterial",
                "Left": "Braço esquerdo",
                "Right": "Braço direito",
            }
        )
        status = self.cli(languages.__file__, "install", "pt-BR", raw=json.dumps(labels))
        self.assertIn("pt-br", status["available"])
        self.assertFalse(status["languages"])
        self.cli(languages.__file__, "set", "pt_BR", "en")
        result = self.cli(REPORT, EXAMPLE, "--demo", "--out", self.root / "saved")
        self.assertEqual(
            [Path(f).name for f in result["files"]],
            ["summary-pt-br.pdf", "diary-pt-br.pdf", "summary-en.pdf", "diary-en.pdf"],
        )
        self.assertIn("Pressão arterial", PdfReader(result["files"][0]).pages[0].extract_text())
        result = self.cli(REPORT, EXAMPLE, "--demo", "--lang", "bg", "--out", self.root / "once")
        self.assertEqual(len(result["files"]), 2)
        self.assertEqual(languages.preference(), ["pt-br", "en"])
        self.assertNotIn("synthetic.csv", (languages.config_dir() / "languages.json").read_text())

    def test_preserve_default_on_failure(self):
        languages.save(["en"])
        with self.assertRaises(ValueError):
            languages.save(["en", "xx-new"])
        self.assertEqual(languages.preference(), ["en"])
        for bad in ["../outside", "en/fr", "..", "", "zh-Hant/../../etc", 1]:
            with self.assertRaises(ValueError):
                languages.tag(bad)
        for tag in languages.BUILTIN:
            self.assertEqual(set(languages.pack(tag)), set(languages.template()))
        with self.assertRaises(ValueError):
            languages.install("en", languages.template())

    def test_invalid_labels(self):
        labels = languages.template()
        key = "Systolic > 180 or diastolic > 120"
        for text in ["", "Systolic > 170 or diastolic > 120", "a\nb", "≥ 180 or > 120"]:
            with self.assertRaises(ValueError):
                languages.install("es", {**labels, key: text})
        with self.assertRaises(ValueError):
            languages.install("es", {"Arm": "Brazo"})
        self.assertNotIn("es", languages.status()["available"])


if __name__ == "__main__":
    unittest.main()
