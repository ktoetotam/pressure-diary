import csv
import json
import os
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "plugin" / "skills"
sys.path.insert(0, str(SKILLS / "bp-report" / "scripts"))
sys.path.insert(0, str(SKILLS / "bp-log" / "scripts"))
import diary  # noqa: E402
import report  # noqa: E402


class DiaryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "source.csv"
        self.out = self.root / "reports"
        self.item = diary.parse(dict(date="2001-04-04", systolic="115", diastolic="79"))

    def test_create_and_reject_duplicate(self):
        cli = [sys.executable, diary.__file__, self.path]
        data = json.dumps(dict(date="2001-04-04", systolic=115, diastolic=79))
        result = subprocess.run(cli, input=data, text=True, capture_output=True, check=True)
        self.assertNotIn("115", result.stdout)
        self.assertEqual(diary.read(self.path), [self.item])
        raw = self.path.read_bytes()
        with self.assertRaises(ValueError):
            diary.append(self.path, self.item)
        self.assertEqual(self.path.read_bytes(), raw)
        self.assertEqual(diary.append(self.path, self.item, repeat=True), 2)
        if os.name == "posix":
            self.assertEqual(self.path.stat().st_mode & 0o077, 0)

    def test_invalid_or_mixed_csv(self):
        for row in (
            "2001-02-29,08:00,110,70,,left",
            "2001-03-01,31:03,115,74,,left",
            "2001-03-01,,=8+8,78,,right",
            "2001-03-01,,115,72,76",
            "2001-03-01,09:00,80,120,70,left",
            "2001-03-01,09:00,100,100,70,left",
        ):
            self.path.write_text(",".join(diary.FIELDS) + "\n" + row)
            with self.assertRaises(ValueError):
                diary.read(self.path)
        self.path.write_text("date,systolic,diastolic,person\n2001-05-01,111,85,Example\n")
        with self.assertRaises(ValueError):
            report.generate(self.path, self.out, ["en"])
        self.assertFalse(self.out.exists())

    def test_ties_rounding_and_gaps(self):
        second = diary.Reading(self.item.day, "10:00", 115, 83, 66, "right")
        third = diary.Reading(self.item.day, "11:00", 110, 90, None, "unknown")
        self.assertEqual(report.pair([self.item, second, third], True), (115, 79))
        self.assertEqual(report.pair([self.item, third]), (113, 85))
        self.assertEqual(report.mean([66, None, 67]), 67)
        self.assertIsNone(report.mean([None]))

    def test_one_day_and_no_pulse(self):
        diary.append(self.path, self.item)
        report.generate(self.path, self.out, ["en"])
        self.assertIn("115/79", PdfReader(self.out / "report-en.pdf").pages[0].extract_text())
        with self.assertRaises(ValueError):
            report.generate(self.path, self.out, ["en"])

    def test_roundtrip_and_privacy(self):
        start = date(2003, 1, 1)
        with self.path.open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow([*diary.FIELDS, "notes"])
            for i in range(153):
                writer.writerow(
                    [
                        start + timedelta(days=i // 9),
                        "08:30",
                        120 + i % 6,
                        77,
                        73 if i % 2 else "",
                        "right",
                        "After rest; mild headache",
                    ]
                )
        result = report.generate(self.path, self.out, ["en", "ru", "bg"])
        self.assertEqual(len(result["files"]), 3)
        for lang in ["en", "ru", "bg"]:
            pdf = PdfReader(self.out / f"report-{lang}.pdf")
            pages = [p.extract_text() for p in pdf.pages]
            self.assertIn("153", pages[0])
            self.assertIn("01.01.2003 – 17.01.2003", pages[0])
            self.assertIn("14.01.2003", pages[1])
            self.assertNotIn("13.01.2003", pages[1])
            self.assertIn("125/77", pages[0])
            self.assertEqual(len(pages), 8)
            self.assertEqual(sum(p.count("08:30") for p in pages[-6:]), 153)
            self.assertIn("After rest; mild headache", pages[-1])
            text = str(pdf.metadata) + " ".join(pages)
            for marker in (self.path.name, str(self.root)):
                self.assertNotIn(marker, text)
            self.assertEqual(pdf.metadata.author, "Pressure Diary")

    def test_synthetic_demo(self):
        source = ROOT / "examples" / "synthetic.csv"
        rows = diary.read(source)
        self.assertEqual(len(set(rows)), 130)
        counts = Counter(r.day for r in rows)
        self.assertEqual(len(counts), 7)
        self.assertGreaterEqual(max(counts.values()), 30)
        self.assertTrue(any(not r.time for r in rows))
        self.assertTrue(any(r.pulse is None for r in rows))
        self.assertTrue(any(r.arm == "unknown" for r in rows))

        def minutes(clock):
            hours, mins = map(int, clock.split(":"))
            return hours * 60 + mins

        close_pairs = sum(
            a.day == b.day
            and bool(a.time and b.time)
            and {a.arm, b.arm} == {"left", "right"}
            and 0 <= minutes(b.time) - minutes(a.time) <= 2
            for a, b in zip(rows, rows[1:])
        )
        self.assertGreaterEqual(close_pairs, 30)
        result = report.generate(source, self.out, ["en", "ru", "bg"], True)
        self.assertEqual(result["readings"], 130)
        self.assertEqual(len(result["files"]), 3)
        labels = {"en": "SYNTHETIC EXAMPLE", "ru": "ВЫМЫШЛЕННЫЕ ДАННЫЕ", "bg": "ПРИМЕРНИ ДАННИ"}
        for path in result["files"]:
            _, lang = Path(path).stem.split("-")
            pages = PdfReader(path).pages
            self.assertEqual(len(pages), 7)
            for page in pages:
                self.assertIn(labels[lang], page.extract_text())

    def test_severe_values(self):
        day = date(2004, 5, 3)
        data = [(179, 109), (180, 87), (154, 110), (187, 122)]
        rows = [diary.Reading(day, "", s, d, None, "unknown") for s, d in data]
        self.assertEqual(list(map(report.exceeds, rows)), [False, True, True, True])
        for row in rows:
            diary.append(self.path, row)
        report.generate(self.path, self.out, ["en"])
        doc = PdfReader(self.out / "report-en.pdf")
        for page in doc.pages[:2]:
            self.assertIn("3 / 4", page.extract_text())
        self.assertIn("187/122", doc.pages[0].extract_text())
        self.assertIn("Grade 3 crisis", doc.pages[0].extract_text())

    def test_batch_json_array_and_partial_failure(self):
        cli = [sys.executable, diary.__file__, self.path]
        batch = json.dumps(
            [
                dict(date="2001-04-01", time="10:18", systolic=136, diastolic=90, pulse=76),
                dict(date="2001-04-01", time="13:40", systolic=132, diastolic=84, pulse=74, arm="left"),
            ]
        )
        result = subprocess.run(cli, input=batch, text=True, capture_output=True, check=True)
        self.assertIn("Recorded 2. Diary rows: 2", result.stdout)
        self.assertEqual(len(diary.read(self.path)), 2)

        bad_batch = json.dumps(
            [
                dict(date="2001-04-02", time="06:18", systolic=145, diastolic=90),
                dict(date="2001-04-02", time="09:00", systolic=80, diastolic=130),
            ]
        )
        failed = subprocess.run(cli, input=bad_batch, text=True, capture_output=True)
        self.assertEqual(failed.returncode, 2)
        self.assertIn("item 2 failed after 1 recorded", failed.stderr)
        self.assertEqual(len(diary.read(self.path)), 3)

    def test_100_day_overview_and_date_filters(self):
        start = date(2002, 1, 1)
        with self.path.open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(diary.FIELDS)
            for d in range(100):
                day = (start + timedelta(days=d)).isoformat()
                writer.writerow([day, "08:15", 160 - d // 4, 96 - d // 6, 94 - d // 5, "left"])
                writer.writerow([day, "20:30", 165 - d // 4, 98 - d // 6, 96 - d // 5, "right"])
        meds = self.root / "meds.json"
        meds.write_text(
            json.dumps(
                {
                    "summary": "BP and pulse improved after starting SampleMed-A on 5 Feb.",
                    "profile": ["65 years", "Non-smoker"],
                    "items": [{"name": "SampleMed-A", "dose": "5 mg", "timing": "Morning", "since": "2002-02-05"}],
                    "milestones": [{"date": "2002-02-05", "label": "Med change", "table_note": "On tablets from 5 Feb"}],
                    "points": [{"title": "Follow-up dose", "detail": "Readings settled.", "ask": "Keep current dose?"}],
                    "day_to_day": ["Measuring: sit 5 min before taking a reading."],
                }
            )
        )
        labs = ROOT / "examples" / "synthetic-labs.json"
        result = report.generate(self.path, self.out, ["en"], demo=True, meds=meds, labs=labs)
        self.assertEqual(result["readings"], 200)
        pdf = PdfReader(self.out / "report-en.pdf")
        # Overview + Recent/Meds + Appointment + Labs + 7 table pages (200 rows + 1 milestone / 30)
        self.assertEqual(len(pdf.pages), 11)
        self.assertIn("About me", pdf.pages[1].extract_text())
        self.assertIn("SampleMed-A", pdf.pages[1].extract_text())
        self.assertIn("Points to raise", pdf.pages[2].extract_text())
        self.assertIn("Day to day", pdf.pages[2].extract_text())
        self.assertIn("Creatinine", pdf.pages[3].extract_text())
        all_text = " ".join(p.extract_text() for p in pdf.pages)
        self.assertIn("On tablets from 5 Feb", all_text)
        recent = report.generate(self.path, self.root / "recent", ["en"], days=14)
        self.assertEqual(recent["readings"], 28)
        since = report.generate(self.path, self.root / "since", ["en"], since="2002-04-01")
        self.assertEqual(since["readings"], 20)

    def test_lock(self):
        lock = self.path.with_name(self.path.name + ".lock")
        lock.touch()
        with self.assertRaises(ValueError):
            diary.append(self.path, self.item)
        self.assertFalse(self.path.exists())
        self.assertTrue(lock.exists())


if __name__ == "__main__":
    unittest.main()
