# /// script
# requires-python = ">=3.11"
# dependencies = ["reportlab==5.1.3", "pypdf==7.4.2", "uharfbuzz==0.57.0", "fonttools==4.69.1", "python-bidi==0.6.12"]
# ///
"""Generate verified, local blood pressure diaries and one-page summaries."""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

from pypdf import PdfReader
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

# Keep path-bearing Python caches out of installed skill folders.
if __name__ == "__main__":
    sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bp-log" / "scripts"))
import languages as locales  # noqa: E402
import lettering  # noqa: E402
from diary import read  # noqa: E402

NAVY, MUTED, GRID = "#142D46", "#496075", "#D5E2EB"
BLUE, TEAL, VIOLET, GOLD = "#2459B4", "#00776D", "#764599", "#AC420E"
RED = "#B51F39"
LIMITS = (180, 120)


def exceeds(row):
    """Count a paired measurement once even when both components cross their limits."""
    return row.sys > LIMITS[0] or row.dia > LIMITS[1]


W, H = A4
L, R = 36, W - 36


def fonts():
    candidates = [
        ("/usr/share/fonts/truetype/dejavu", "DejaVuSans", "DejaVuSans-Bold"),
        ("/usr/share/fonts/dejavu-sans-fonts", "DejaVuSans", "DejaVuSans-Bold"),
        (
            "/usr/share/fonts/truetype/liberation2",
            "LiberationSans-Regular",
            "LiberationSans-Bold",
        ),
        ("/System/Library/Fonts/Supplemental", "Arial", "Arial Bold"),
        (
            os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts"),
            "arial",
            "arialbd",
        ),
    ]
    for folder, regular, bold in candidates:
        files = [Path(folder) / (name + ".ttf") for name in (regular, bold)]
        if all(path.is_file() for path in files):
            for name, file in zip(("Book", "Bold"), files):
                pdfmetrics.registerFont(TTFont(name, str(file)))
            return
    raise ValueError("Install DejaVu Sans regular and bold (fonts-dejavu-core on Debian/Ubuntu)")


def mean(values):
    nums = [n for n in values if n is not None]
    return (2 * sum(nums) + len(nums)) // (2 * len(nums)) if nums else None


def pair(rows, peak=False):
    if peak:
        high = max(rows, key=lambda r: r.sys)
        return high.sys, high.dia
    return mean(r.sys for r in rows), mean(r.dia for r in rows)


def pair_text(rows, peak=False):
    upper, lower = pair(rows, peak)
    return f"{upper}/{lower}"


def span(days):
    def fmt(day):
        return day.strftime("%d.%m.%Y")

    return fmt(days[0]) if days[0] == days[-1] else fmt(days[0]) + " – " + fmt(days[-1])


def batches(items, size):
    for i in range(0, len(items), size):
        yield items[i : i + size]


class Document:
    def __init__(self, path, rows, lang, demo):
        self.lang = lang
        self.labels = locales.pack(lang)
        self.demo = demo
        self.c = Canvas(str(path), pagesize=A4, invariant=1, pageCompression=1)
        self.c.setTitle("Pressure Diary" + (" | Synthetic example" if demo else ""))
        self.c.setAuthor("Pressure Diary")
        self.c.setCreator("Pressure Diary")
        self.rows = rows
        self.groups = defaultdict(list)
        for r in rows:
            self.groups[r.day].append(r)
        self.days = sorted(self.groups)
        self.low = min(40, min(min(r.sys, r.dia) for r in rows) // 20 * 20)
        self.high = max(220, ((max(max(r.sys, r.dia) for r in rows) + 19) // 20) * 20)

    def t(self, key):
        return self.labels[key]

    def text(self, x, y, value, size=10, color=NAVY, bold=False, align="left", limit=None):
        self.c.setFillColor(HexColor(color))
        lettering.draw(self.c, str(value), self.lang, x, H - y, size, bold, align, limit or R - L)

    def line(self, x, y, x2, y2, color=GRID, width=0.6):
        self.c.setStrokeColor(HexColor(color))
        self.c.setLineWidth(width)
        self.c.line(x, H - y, x2, H - y2)

    def rect(self, x, y, w, h, color="#F1F6F9"):
        self.c.setFillColor(HexColor(color))
        self.c.rect(x, H - y - h, w, h, fill=1, stroke=0)

    def dot(self, x, y, color, radius=2.5):
        self.c.setFillColor(HexColor(color))
        self.c.circle(x, H - y, radius, fill=1, stroke=0)

    def header(self, title, days, kind):
        self.text(L, 34, kind, 9, TEAL, True, limit=250)
        if self.demo:
            self.text(
                R,
                34,
                self.t("SYNTHETIC EXAMPLE"),
                9,
                GOLD,
                True,
                "right",
                limit=255,
            )
        self.text(L, 67, title, 22, NAVY, True)
        self.text(L, 87, span(days), 11, MUTED)

    def finish(self, single=False):
        self.line(L, 800, R, 800)
        self.text(
            L,
            818,
            self.t("Home readings") + "   /   " + span(self.days),
            9,
            MUTED,
            limit=385,
        )
        self.text(
            R,
            818,
            "Pressure Diary" + ("" if single else f"    /    {self.c.getPageNumber()}"),
            9,
            MUTED,
            True,
            "right",
        )
        self.c.showPage()

    def diamond(self, x, y, size=4.5):
        c = self.c
        c.saveState()
        c.setFillColor(HexColor(RED))
        c.setStrokeColor(HexColor("#ffffff"))
        c.setLineWidth(0.9)
        path = c.beginPath()
        path.moveTo(x, H - y + size)
        path.lineTo(x + size, H - y)
        path.lineTo(x, H - y - size)
        path.lineTo(x - size, H - y)
        path.close()
        c.drawPath(path, stroke=1, fill=1)
        c.restoreState()

    def legend(self, y):
        for x, label, color in [
            (L + 4, self.t("Systolic"), BLUE),
            (L + 93, self.t("Diastolic"), TEAL),
        ]:
            self.dot(x, y - 3, color, 3.3)
            self.text(x + 9, y, label, 10, color, True, limit=72)
        label = self.t("Systolic > 180 or diastolic > 120")
        self.diamond(L + 192, y - 3)
        self.text(L + 201, y, label, 9.5, RED, True, limit=248)
        self.text(R, y, self.t("mmHg"), 10, MUTED, False, "right", limit=68)

    def graph(self, data, top, height, left, right, *, daily=False, readings=True):
        lo, hi = self.low, self.high

        def y(v):
            return top + height * (hi - v) / (hi - lo)

        if readings:
            self.rect(left - 5, top, right - left + 10, y(180) - top, "#FDF0F1")
        ticks = list(range(60, hi + 1, 40 if hi - lo <= 240 else 120))
        if readings and 180 not in ticks:
            ticks.append(180)
        for tick in ticks:
            flag = tick == 180 and readings
            if flag:
                self.c.setDash(4, 3)
            self.line(left - 5, y(tick), right + 5, y(tick), "#DA8593" if flag else GRID)
            self.c.setDash()
            self.text(
                left - (20 if daily else 10),
                y(tick) + 3,
                tick,
                9 if daily else 8,
                RED if flag else MUTED,
                flag,
                "right",
            )
        xs = (
            [(left + right) / 2]
            if len(data) == 1
            else [left + i * (right - left) / (len(data) - 1) for i in range(len(data))]
        )
        for j, color in enumerate([BLUE, TEAL]):
            for k in range(1, len(data)):
                self.line(
                    xs[k - 1],
                    y(data[k - 1][j]),
                    xs[k],
                    y(data[k][j]),
                    color,
                    1.8 if daily else 1.45,
                )
            for x, row in zip(xs, data):
                self.dot(x, y(row[j]), color, 3.6 if daily else min(2.6, 155 / len(xs)))
                if daily:
                    offset = -9 if ((row[0] >= row[1]) == (j == 0)) else 17
                    marked = readings and row[j] > LIMITS[j]
                    self.text(
                        x, y(row[j]) + offset, row[j], 11, RED if marked else color, True, "center"
                    )
        if readings:
            for x, row in zip(xs, data):
                for v, limit in zip(row, LIMITS):
                    if v > limit:
                        self.diamond(x, y(v), 5.4 if daily else min(4.7, 224 / len(xs)))
        return xs

    def overview(self, days, *, archive=False, single=False):
        rows = [r for d in days for r in self.groups[d]] if archive else self.rows
        self.header(
            self.t("Blood pressure"),
            days if archive else self.days,
            self.t("Appendix") if archive else self.t("Visit summary"),
        )
        self.rect(L, 104, R - L, 74)
        peak = max(rows, key=lambda r: r.sys)
        cells = [
            (self.t("Average BP"), pair_text(rows), self.t("mmHg")),
            (
                self.t("Peak BP"),
                pair_text(rows, True),
                peak.day.strftime("%d.%m.%Y"),
            ),
            (
                self.t("Mean pulse"),
                mean(r.pulse for r in rows) or "—",
                self.t("bpm"),
            ),
            (
                self.t("Above threshold"),
                f"{sum(exceeds(r) for r in rows)} / {len(rows)}",
                self.t("Readings"),
            ),
        ]
        for i, (label, v, unit) in enumerate(cells):
            x = L + i * (R - L) / 4
            if i:
                self.line(x, 116, x, 166)
            self.text(x + 11, 122, label, 10, MUTED, limit=113)
            self.text(
                x + 11,
                148,
                v,
                min(18, 107 / pdfmetrics.stringWidth(str(v), "Bold", 1)),
                RED if (i == 1 and exceeds(peak)) or (i == 3 and any(map(exceeds, rows))) else NAVY,
                True,
            )
            self.text(x + 11, 166, unit, 9, MUTED, limit=113)
        self.legend(204)
        for high, base in [(False, 222), (True, 505)]:
            self.line(L, base, R, base)
            title = self.t("Daily peak") if high else self.t("Daily average")
            self.text(L, base + 23, title, 14, NAVY, True, limit=350)
            self.text(R, base + 23, span(days), 9.5, MUTED, False, "right")
            description = (
                self.t("Highest systolic and its paired diastolic. Time below each date.")
                if high
                else self.t("All readings for each day. Counts below each date.")
            )
            self.text(L, base + 40, description, 9, MUTED)
            xs = self.graph(
                [pair(self.groups[d], high) for d in days],
                base + 68,
                148,
                L + 48,
                R - 22,
                daily=True,
                readings=high,
            )
            for x, d in zip(xs, days):
                group = self.groups[d]
                self.text(x, base + 247, d.strftime("%d.%m"), 10, NAVY, True, "center")
                small = (
                    (max(group, key=lambda r: r.sys).time or "—") if high else f"n = {len(group)}"
                )
                self.text(x, base + 263, small, 9, MUTED, False, "center")
        self.finish(single)

    def detail(self, days, *, archive=False):
        rows = [r for d in days for r in self.groups[d]]
        total = sum(exceeds(r) for r in rows)
        self.text(
            L,
            31,
            self.t("APPENDIX") if archive else self.t("HOME READINGS"),
            9,
            TEAL,
            True,
            limit=250,
        )
        if self.demo:
            self.text(
                R,
                31,
                self.t("SYNTHETIC EXAMPLE"),
                9,
                GOLD,
                True,
                "right",
                limit=255,
            )
        self.text(
            L,
            59,
            self.t("Blood pressure"),
            20,
            NAVY,
            True,
            limit=393,
        )
        self.text(L, 77, span(days), 10, MUTED)
        notice = self.t("Above threshold")
        self.rect(R - 116, 41, 116, 43, "#FCE8EC" if total else "#F1F6F9")
        self.text(R - 58, 60, f"{total} / {len(rows)}", 15, RED if total else NAVY, True, "center")
        self.text(R - 58, 75, notice, 9, RED if total else MUTED, True, "center", limit=108)
        self.legend(102)
        stride = min(243, 653 / len(days))
        for index, d in enumerate(days):
            group = self.groups[d]
            base = 115 + stride * index
            self.line(L, base, R, base)
            info_y = base + 16
            peak = max(group, key=lambda r: r.sys)
            count = sum(exceeds(r) for r in group)
            self.text(L, info_y, d.strftime("%d.%m.%Y"), 9, NAVY, True)
            self.text(L + 70, info_y, self.t("Mean") + " " + pair_text(group), 9, NAVY, limit=99)
            self.text(
                L + 175,
                info_y,
                self.t("Peak") + " " + pair_text(group, True) + " · " + (peak.time or "—"),
                9,
                RED if exceeds(peak) else NAVY,
                True,
                limit=123,
            )
            self.text(
                L + 304,
                info_y,
                self.t("Avg pulse") + " " + str(mean(r.pulse for r in group) or "—"),
                8.5,
                MUTED,
                limit=94,
            )
            if count:
                self.rect(R - 119, base + 4, 119, 16, "#FCE8EC")
            self.text(
                R - 5,
                info_y,
                notice + f"  {count}/{len(group)}",
                8.5,
                RED if count else MUTED,
                bool(count),
                "right",
                limit=110,
            )
            xs = self.graph([(r.sys, r.dia) for r in group], base + 28, stride - 51, L + 35, R - 16)
            for k in sorted({round(i * (len(group) - 1) / 8) for i in range(9)}):
                self.text(
                    xs[k], base + stride - 7, group[k].time or "—", 8.5, MUTED, False, "center"
                )
        self.text(
            L,
            780,
            self.t(
                "Shading marks systolic above 180. Diamonds mark values above AHA adult thresholds."
            ),
            8.1,
            MUTED,
        )
        self.text(
            L,
            792,
            self.t(
                "Entry order, equal spacing. Selected times only. Dash = missing. Pulse in bpm."
            ),
            8.1,
            MUTED,
        )
        self.finish()

    def table(self):
        names = [
            self.t("No."),
            self.t("Date"),
            self.t("Time"),
            self.t("Sys"),
            self.t("Dia"),
            self.t("Pulse"),
            self.t("Arm"),
        ]
        arms = {
            "left": self.t("Left"),
            "right": self.t("Right"),
            "unknown": "—",
        }
        cols = [L + 22, L + 113, L + 202, L + 275, L + 335, L + 408, L + 483]
        entries = sorted(enumerate(self.rows, 1), key=lambda p: p[1].day)
        for chunk in batches(entries, 30):
            self.header(
                self.t("Measurements"),
                [chunk[0][1].day, chunk[-1][1].day],
                self.t("Appendix"),
            )
            self.text(
                R,
                87,
                self.t("mmHg  /  bpm"),
                9,
                MUTED,
                False,
                "right",
            )
            self.rect(L, 103, R - L, 25, NAVY)
            for x, label, width in zip(cols, names, [39, 93, 76, 59, 53, 70, 69]):
                self.text(x, 120, label, 10, "#FFFFFF", True, "center", limit=width)
            for j, (num, r) in enumerate(chunk):
                y = 128 + 22 * j
                if j % 2 == 0:
                    self.rect(L, y, R - L, 22)
                values = (
                    num,
                    r.day.strftime("%d.%m.%Y"),
                    r.time or "—",
                    r.sys,
                    r.dia,
                    r.pulse or "—",
                    arms[r.arm],
                )
                for i, (x, v) in enumerate(zip(cols, values)):
                    self.text(
                        x,
                        y + 15,
                        v,
                        10,
                        {3: BLUE, 4: TEAL, 5: VIOLET}.get(i, NAVY),
                        i in (3, 4),
                        "center",
                        limit=68,
                    )
                self.expected.append(list(map(str, values)))
            self.finish()

    def render(self, full):
        self.expected = []
        if full:
            self.detail(self.days[-5:])
        self.overview(self.days[-10:], single=not full)
        if full:
            for days in batches(self.days[:-10], 10):
                self.overview(days, archive=True)
            for days in batches(self.days[:-5], 5):
                self.detail(days, archive=True)
            self.table()
        self.c.save()


def verify(path, expected):
    pdf = PdfReader(str(path), strict=True)
    if not expected:
        if len(pdf.pages) != 1 or not pdf.pages[0].extract_text().strip():
            raise ValueError("summary validation failed")
        return
    pages = list(batches(expected, 30))
    for page, records in zip(list(pdf.pages)[-len(pages) :], pages, strict=True):
        tokens = []

        def visual_text(op, args, *_):
            if op == b"BDC" and len(args) > 1 and isinstance(args[1], dict):
                tokens.extend(str(args[1].get("/ActualText", "")).split())

        page.extract_text(
            visitor_text=lambda value, *_: tokens.extend(value.split()),
            visitor_operand_before=visual_text,
        )
        actual = [token for record in records for v in record for token in v.split()]
        if not any(tokens[i : i + len(actual)] == actual for i in range(len(tokens))):
            raise ValueError("table validation failed")


def generate(source, out, languages, demo=False):
    languages = locales.normalized(list(languages))
    for language in languages:
        locales.pack(language)
    rows = read(source)
    if not rows:
        raise ValueError("empty diary")
    if out.exists() or out.is_symlink():
        raise ValueError("choose a new output directory")
    fonts()
    out.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    files = []
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        for lang in dict.fromkeys(languages):
            for kind in ("summary", "diary"):
                name = f"{kind}-{lang}.pdf"
                target = Path(tmp) / name
                doc = Document(target, rows, lang, demo)
                doc.render(kind == "diary")
                target.chmod(0o600)
                verify(target, doc.expected)
                files.append(name)
        out.mkdir(mode=0o700)
        for name in files:
            (Path(tmp) / name).replace(out / name)
    return {"readings": len(rows), "files": [str(out / name) for name in files]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--lang", nargs="+", metavar="TAG", help="override saved languages for this run"
    )
    parser.add_argument("--demo", action="store_true", help="mark synthetic example pages")
    args = parser.parse_args()
    try:
        print(json.dumps(generate(args.csv, args.out, locales.resolve(args.lang), args.demo)))
    except (ValueError, OSError, csv.Error) as exc:
        parser.exit(2, f"Could not generate report: {exc}\n")
