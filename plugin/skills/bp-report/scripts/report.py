# /// script
# requires-python = ">=3.11"
# dependencies = ["reportlab==5.1.3", "pypdf==7.4.2"]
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
from diary import read  # noqa: E402

NAVY, MUTED, GRID = "#142D46", "#496075", "#D5E2EB"
BLUE, TEAL, VIOLET, GOLD = "#2459B4", "#00776D", "#764599", "#AC420E"
W, H = A4
L, R = 36, W - 36
LANG = ("en", "ru", "bg")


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

    return fmt(days[0]) if len(days) == 1 else fmt(days[0]) + " – " + fmt(days[-1])


def batches(items, size):
    for i in range(0, len(items), size):
        yield items[i : i + size]


class Document:
    def __init__(self, path, rows, lang, demo):
        self.lang = LANG.index(lang)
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
        self.low = max(0, min(min(r.dia, r.sys) for r in rows) // 20 * 20 - 20)
        high = max(max(r.sys, r.dia) for r in rows)
        self.step = max(20, ((high + 9 - self.low + 39) // 40) * 10)
        self.high = self.low + 4 * self.step
        pulse = [r.pulse for r in rows if r.pulse is not None]
        self.plow = max(0, min(pulse + [50]) // 10 * 10)
        self.phigh = ((max(pulse + [100]) + 9) // 10) * 10

    def t(self, en, ru, bg):
        return (en, ru, bg)[self.lang]

    def text(self, x, y, value, size=10, color=NAVY, bold=False, align="left"):
        c = self.c
        c.setFillColor(HexColor(color))
        c.setFont("Bold" if bold else "Book", size)
        draw = {
            "left": c.drawString,
            "center": c.drawCentredString,
            "right": c.drawRightString,
        }
        draw[align](x, H - y, str(value))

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
        self.text(L, 34, kind.upper(), 9, TEAL, True)
        if self.demo:
            self.text(
                R,
                34,
                self.t("SYNTHETIC EXAMPLE", "ВЫМЫШЛЕННЫЕ ДАННЫЕ", "ПРИМЕРНИ ДАННИ"),
                9,
                GOLD,
                True,
                "right",
            )
        self.text(L, 67, title, 22, NAVY, True)
        self.text(L, 87, span(days), 11, MUTED)

    def finish(self, single=False):
        self.line(L, 800, R, 800)
        self.text(
            L,
            818,
            self.t("Home readings", "Домашние измерения", "Домашни измервания")
            + "   /   "
            + span(self.days),
            9,
            MUTED,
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

    def legend(self, y, pulse=False):
        for x, label, color in [
            (L + 4, self.t("Systolic", "Верхнее", "Горно"), BLUE),
            (L + 114, self.t("Diastolic", "Нижнее", "Долно"), TEAL),
        ]:
            self.dot(x, y - 3, color, 3.3)
            self.text(x + 9, y, label, 10, color, True)
        if pulse:
            self.dot(L + 226, y - 3, VIOLET, 3.3)
            self.text(
                L + 235,
                y,
                self.t("Pulse · bpm", "Пульс · уд/мин", "Пулс · уд./мин"),
                10,
                VIOLET,
                True,
            )
        self.text(R, y, self.t("mmHg", "мм рт. ст.", "mmHg"), 10, MUTED, False, "right")

    def graph(self, data, top, height, left, right, *, daily=False, pulse=False):
        lo, hi = (self.plow, self.phigh) if pulse else (self.low, self.high)

        def y(v):
            return top + height * (hi - v) / (hi - lo)

        if pulse:
            self.rect(left - 5, top - 3, right - left + 10, height + 6, "#F6F3FA")
        for tick in [lo, hi] if pulse else range(lo, hi + 1, self.step):
            if not pulse:
                self.line(left - 4, y(tick), right + 4, y(tick))
            self.text(
                left - 9,
                y(tick) + 3,
                tick,
                9 if daily else 7.5,
                VIOLET if pulse else MUTED,
                False,
                "right",
            )
        xs = (
            [(left + right) / 2]
            if len(data) == 1
            else [left + i * (right - left) / (len(data) - 1) for i in range(len(data))]
        )
        for j, color in enumerate([VIOLET] if pulse else [BLUE, TEAL]):
            prev = None
            for x, row in zip(xs, data):
                v = row[j]
                if v is None:
                    prev = None
                    continue
                pos = (x, y(v))
                if prev:
                    self.line(*prev, *pos, color, 1.8 if daily else 1.15)
                prev = pos
            for x, row in zip(xs, data):
                if row[j] is None:
                    continue
                self.dot(x, y(row[j]), color, 3.6 if daily else min(2.6, 100 / len(xs)))
                if daily:
                    offset = -9 if ((row[0] >= row[1]) == (j == 0)) else 17
                    self.text(x, y(row[j]) + offset, row[j], 11, color, True, "center")
        return xs

    def overview(self, days, *, archive=False, single=False):
        t = self.t
        rows = [r for d in days for r in self.groups[d]] if archive else self.rows
        self.header(
            t("Blood pressure", "Артериальное давление", "Артериално налягане"),
            days if archive else self.days,
            t("Appendix", "Приложение", "Приложение")
            if archive
            else t("Visit summary", "Для врача", "За лекаря"),
        )
        self.rect(L, 104, R - L, 74)
        peak = max(rows, key=lambda r: r.sys)
        cells = [
            (t("Average BP", "Среднее АД", "Средно АН"), pair_text(rows), "mmHg"),
            (
                t("Peak BP", "Пик АД", "Пик на АН"),
                pair_text(rows, True),
                peak.day.strftime("%d.%m.%Y"),
            ),
            (
                t("Mean pulse", "Средний пульс", "Среден пулс"),
                mean(r.pulse for r in rows) or "—",
                t("bpm", "уд/мин", "уд./мин"),
            ),
            (
                t("SBP > 180", "САД > 180", "САН > 180"),
                f"{sum(r.sys > 180 for r in rows)} / {len(rows)}",
                t("Readings", "Измерения", "Измервания"),
            ),
        ]
        for i, (label, v, unit) in enumerate(cells):
            x = L + i * (R - L) / 4
            if i:
                self.line(x, 116, x, 166)
            self.text(x + 11, 122, label, 10, MUTED)
            self.text(
                x + 11,
                148,
                v,
                min(18, 107 / pdfmetrics.stringWidth(str(v), "Bold", 1)),
                NAVY,
                True,
            )
            self.text(x + 11, 166, unit, 9, MUTED)
        self.legend(204)
        for high, base in [(False, 222), (True, 505)]:
            self.line(L, base, R, base)
            title = (
                t("Daily peak", "Пик за день", "Дневен пик")
                if high
                else t("Daily average", "Среднее за день", "Средно за деня")
            )
            self.text(L, base + 23, title, 14, NAVY, True)
            self.text(R, base + 23, span(days), 9.5, MUTED, False, "right")
            description = (
                t(
                    "Highest systolic and its paired diastolic. Time below each date.",
                    "Максимальное верхнее и нижнее из того же замера. Под датой указано время.",
                    "Най-високата горна стойност и долната от същото измерване. Под датата е часът.",
                )
                if high
                else t(
                    "All readings for each day. Counts below each date.",
                    "Среднее всех замеров за день. Под датой указано число замеров.",
                    "Средно от всички измервания за деня. Под датата е посочен броят им.",
                )
            )
            self.text(L, base + 40, description, 9, MUTED)
            xs = self.graph(
                [pair(self.groups[d], high) for d in days],
                base + 68,
                148,
                L + 48,
                R - 22,
                daily=True,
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
        t = self.t
        self.header(
            t("Blood pressure & pulse", "Давление и пульс", "Кръвно налягане и пулс"),
            days,
            t("Appendix", "Приложение", "Приложение")
            if archive
            else t(
                "Latest recorded days",
                "Последние дни наблюдения",
                "Последни дни с измервания",
            ),
        )
        self.legend(111, True)
        for index, d in enumerate(days):
            group = self.groups[d]
            base = 125 + 128 * index
            self.line(L, base, R, base)
            self.text(L, base + 20, d.strftime("%d.%m.%Y"), 12, NAVY, True)
            self.text(L, base + 35, f"n = {len(group)}", 9, MUTED)
            for j, (label, value, color) in enumerate(
                [
                    (t("Mean", "Среднее", "Средно"), pair_text(group), NAVY),
                    (t("Peak", "Пик", "Пик"), pair_text(group, True), GOLD),
                    (
                        t("Pulse avg.", "Пульс ср.", "Ср. пулс"),
                        mean(r.pulse for r in group) or "—",
                        VIOLET,
                    ),
                ]
            ):
                self.text(L, base + 57 + j * 20, label, 9, MUTED)
                self.text(L + 113, base + 57 + j * 20, value, 10.5, color, True, "right")
            self.line(L + 122, base + 10, L + 122, base + 113)
            xs = self.graph([(r.sys, r.dia) for r in group], base + 12, 57, L + 158, R - 16)
            self.graph([(r.pulse,) for r in group], base + 82, 20, L + 158, R - 16, pulse=True)
            count = min(7, len(group))
            for i in range(count):
                k = round(i * (len(group) - 1) / max(1, count - 1))
                self.text(xs[k], base + 119, group[k].time or "—", 8.5, NAVY, False, "center")
        self.text(
            L,
            785,
            t(
                "Points follow entry order at equal spacing. Selected times shown. A dash means unknown.",
                "Точки идут в порядке записи с равным шагом. Указано время части замеров. Прочерк — нет данных.",
                "Равни интервали по ред на записване. Показани са избрани часове. Тире означава липсващи данни.",
            ),
            8.6,
            MUTED,
        )
        self.finish()

    def table(self):
        t = self.t
        names = [
            t("No.", "№", "№"),
            t("Date", "Дата", "Дата"),
            t("Time", "Время", "Час"),
            t("Sys", "САД", "САН"),
            t("Dia", "ДАД", "ДАН"),
            t("Pulse", "Пульс", "Пулс"),
            t("Arm", "Рука", "Ръка"),
        ]
        arms = {
            "left": t("Left", "Левая", "Лява"),
            "right": t("Right", "Правая", "Дясна"),
            "unknown": "—",
        }
        cols = [L + 22, L + 113, L + 202, L + 275, L + 335, L + 408, L + 483]
        entries = sorted(enumerate(self.rows, 1), key=lambda p: p[1].day)
        for chunk in batches(entries, 30):
            self.header(
                t("Measurements", "Дневник измерений", "Дневник на измерванията"),
                [chunk[0][1].day, chunk[-1][1].day],
                t("Appendix", "Приложение", "Приложение"),
            )
            self.text(
                R,
                87,
                t("mmHg  /  bpm", "мм рт. ст.  /  уд/мин", "mmHg  /  уд./мин"),
                9,
                MUTED,
                False,
                "right",
            )
            self.rect(L, 103, R - L, 25, NAVY)
            for x, label in zip(cols, names):
                self.text(x, 120, label, 10, "#FFFFFF", True, "center")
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
        tokens = page.extract_text().split()
        actual = [v for record in records for v in record]
        if not any(tokens[i : i + len(actual)] == actual for i in range(len(tokens))):
            raise ValueError("table validation failed")


def generate(source, out, languages, demo=False):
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
    parser.add_argument("--lang", nargs="+", choices=LANG, default=["en"])
    parser.add_argument("--demo", action="store_true", help="mark synthetic example pages")
    args = parser.parse_args()
    try:
        print(json.dumps(generate(args.csv, args.out, args.lang, args.demo)))
    except (ValueError, OSError, csv.Error) as exc:
        parser.exit(2, f"Could not generate report: {exc}\n")
