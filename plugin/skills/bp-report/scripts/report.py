# /// script
# requires-python = ">=3.11"
# dependencies = ["reportlab==5.1.3", "pypdf==7.4.2", "uharfbuzz==0.57.0", "fonttools==4.69.1", "python-bidi==0.6.12"]
# ///
"""Generate a single unified, verified local blood pressure report PDF."""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import tempfile
from collections import defaultdict
from datetime import date, timedelta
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
ORANGE = "#D96B00"
AMBER = "#B8860B"
GREEN = "#1E7D46"

# Hypertension grade bands (ESC/ESH & AHA adult thresholds)
# Grade 3 (Severe / Call emergency): sys >= 180 or dia >= 110 (severe threshold >180/>120 highlighted)
# Grade 2: sys 160-179 or dia 100-109
# Grade 1: sys 140-159 or dia 90-99
# Normal / Elevated: sys < 140 and dia < 90
# Hypertension grade bands for systolic (>=140) — keep <140 neutral so elevated diastolic (90-120+) never sits on green!
LIMITS = (180, 120)

BANDS = [
    (140, 160, "#FEF9E7"),  # Systolic Grade 1 (soft yellow)
    (160, 180, "#FEF0E1"),  # Systolic Grade 2 (soft orange)
    (180, 999, "#FCE8EC"),  # Systolic Grade 3 — Call emergency (soft red)
]


def sys_grade(val):
    if val >= 180:
        return 3
    if val >= 160:
        return 2
    if val >= 140:
        return 1
    return 0


def dia_grade(val):
    if val >= 110:
        return 3
    if val >= 100:
        return 2
    if val >= 90:
        return 1
    return 0


def grade(row):
    """Classify reading by adult hypertension grade (0=Normal, 1=Grade 1, 2=Grade 2, 3=Grade 3)."""
    return max(sys_grade(row.sys), dia_grade(row.dia))


def grade_color(level):
    return {0: GREEN, 1: AMBER, 2: ORANGE, 3: RED}[level]


def exceeds(row):
    """Count any Grade 3 reading (systolic >= 180 or diastolic >= 110) once per measurement."""
    return grade(row) == 3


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


def pulse_stat(rows, peak=False):
    vals = [r.pulse for r in rows if r.pulse is not None]
    if not vals:
        return None
    return max(vals) if peak else mean(vals)


def span(days):
    def fmt(day):
        return day.strftime("%d.%m.%Y")

    return fmt(days[0]) if days[0] == days[-1] else fmt(days[0]) + " – " + fmt(days[-1])


def batches(items, size):
    for i in range(0, len(items), size):
        yield items[i : i + size]


def wrap_text(text, max_width, size=8.2, bold=False, max_lines=5):
    """Word-wrap text using actual PDF font width so lines span the full card cleanly."""
    font = "Bold" if bold else "Book"
    words = text.split()
    lines, cur = [], ""
    for w in words:
        candidate = (cur + " " + w).strip()
        if pdfmetrics.stringWidth(candidate, font, size) <= max_width:
            cur = candidate
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        while lines[-1] and pdfmetrics.stringWidth(lines[-1] + "…", font, size) > max_width:
            lines[-1] = lines[-1].rsplit(" ", 1)[0] if " " in lines[-1] else lines[-1][:-1]
        lines[-1] = lines[-1].rstrip(" ,;:") + "…"
    return lines


def short_tag(reading):
    """Extract a compact chart tag (e.g. 'rested', 'headache', 'lying', 'after dose') from a reading."""
    txt = (reading.notes or "").lower()
    tags = []
    if "headache" in txt:
        tags.append("headache")
    elif "dizzy" in txt or "tingling" in txt:
        tags.append("symptoms")
    if "lying" in txt:
        tags.append("lying")
    elif "rest" in txt or reading.rested.lower() in {"yes", "true", "1", "rested"}:
        tags.append("rested")
    if "before" in txt and ("dose" in txt or "tablet" in txt):
        tags.append("pre-dose")
    elif "after" in txt and ("dose" in txt or "tablet" in txt):
        tags.append("post-dose")
    if reading.arm in ("left", "right") and len(tags) < 2:
        tags.append("L" if reading.arm == "left" else "R")
    return ", ".join(tags[:2])


def load_medications(meds_path: Path | None):
    """Load optional medication plan, 1-minute doctor summary, profile, points, and day-to-day notes."""
    if meds_path is None:
        return None
    raw = meds_path.read_text(encoding="utf-8").strip()
    if not raw:
        return None
    if meds_path.suffix.lower() == ".json":
        data = json.loads(raw)
        if isinstance(data, list):
            return {
                "items": data,
                "summary": "",
                "milestones": [],
                "points": [],
                "profile": [],
                "day_to_day": [],
                "footer_note": "",
            }
        return {
            "items": list(data.get("items", [])),
            "summary": str(data.get("summary", "")).strip(),
            "milestones": list(data.get("milestones", [])),
            "points": list(data.get("points", [])),
            "profile": list(data.get("profile", [])),
            "day_to_day": list(data.get("day_to_day", [])),
            "footer_note": str(data.get("footer_note", "")).strip(),
        }
    # Parse markdown table or bullet lines into clean medication rows
    items = []
    for line in raw.splitlines():
        s = line.strip()
        if s.startswith("|") and s.endswith("|") and "---" not in s:
            cols = [c.strip() for c in s.strip("|").split("|")]
            if cols and cols[0].lower() not in {"time", "medication", "name"}:
                items.append(
                    {
                        "timing": cols[0] if len(cols) > 0 else "",
                        "name": cols[1] if len(cols) > 1 else "",
                        "dose": cols[2] if len(cols) > 2 else "",
                        "notes": cols[3] if len(cols) > 3 else "",
                    }
                )
        elif s.startswith(("- ", "* ")):
            items.append({"name": s[2:].strip(), "dose": "", "timing": "", "notes": ""})
    return {
        "items": items,
        "summary": "",
        "milestones": [],
        "points": [],
        "profile": [],
        "day_to_day": [],
        "footer_note": "",
    }


def load_labs(labs_path: Path | None):
    """Load optional blood tests, urine tests, ECG, and checks JSON."""
    if labs_path is None:
        return None
    raw = labs_path.read_text(encoding="utf-8").strip()
    if not raw:
        return None
    data = json.loads(raw)
    return {
        "panelDate": str(data.get("panelDate", "")).strip(),
        "evidence": str(data.get("evidence", "")).strip(),
        "markers": list(data.get("markers", [])),
        "checks": list(data.get("checks", [])),
    }


class Document:
    def __init__(self, path, rows, lang, demo, meds=None, labs=None):
        self.lang = lang
        self.labels = locales.pack(lang)
        self.demo = demo
        self.meds = meds
        self.labs = labs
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
        self.expected = []
        self.table_pages = []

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
        self.text(L, 64, title, 21, NAVY, True)
        self.text(L, 82, span(days), 10.5, MUTED)

    def finish(self):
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
            f"Pressure Diary    /    {self.c.getPageNumber()}",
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

    def grade_legend(self, y):
        # Row 1: Series + severe threshold
        for x, label, color, lim in [
            (L + 4, self.t("Systolic"), BLUE, 65),
            (L + 80, self.t("Diastolic"), TEAL, 65),
        ]:
            self.dot(x, y - 3, color, 3.2)
            self.text(x + 9, y, label, 9.5, color, True, limit=lim)
        self.diamond(L + 162, y - 3, 4.0)
        self.text(
            L + 170,
            y,
            "Grade 3 crisis (sys ≥ 180 or dia ≥ 110)",
            9,
            RED,
            True,
            limit=240,
        )
        self.text(R, y, self.t("mmHg"), 9.5, MUTED, False, "right", limit=68)
        # Row 2: Color-coded hypertension grade dots (apply to BOTH systolic and diastolic!)
        y2 = y + 14
        swatches = [
            (L, GREEN, "<140/90 Normal"),
            (L + 95, AMBER, "140–159 / 90–99 G1"),
            (L + 215, ORANGE, "160–179 / 100–109 G2"),
            (L + 350, RED, "≥180 / ≥110 G3 (Emergency)"),
        ]
        for sx, fg, lbl in swatches:
            self.dot(sx + 4, y2 - 3, fg, 3.0)
            self.text(sx + 11, y2, lbl, 8.0, fg, True, limit=185)

    def bp_graph(self, data, top, height, left, right, *, daily=False, readings=True, days=None):
        lo, hi = self.low, self.high

        def y(v):
            return top + height * (hi - v) / (hi - lo)

        # Color-coded hypertension grade bands
        for b_lo, b_hi, color in BANDS:
            clamped_lo = max(lo, b_lo)
            clamped_hi = min(hi, b_hi)
            if clamped_hi > clamped_lo:
                self.rect(left - 5, y(clamped_hi), right - left + 10, y(clamped_lo) - y(clamped_hi), color)

        # Subtle diastolic Grade 3 crisis reference line at 110 mmHg
        if lo <= 110 <= hi:
            self.c.setDash(2, 2)
            self.line(left - 5, y(110), right + 5, y(110), "#DA8593", 0.65)
            self.c.setDash()
            if daily:
                self.text(right + 3, y(110) + 2, "D110", 6.5, RED, True, "left", limit=24)

        ticks = [60, 90, 110, 140, 160, 180, 220]
        if hi > 220:
            ticks.append(hi)
        for tick in ticks:
            if tick < lo or tick > hi:
                continue
            flag = tick in (110, 180)
            if tick in (90, 140, 160, 180):
                self.c.setDash(3, 3)
            line_col = {90: "#D4B84A", 110: "#DA8593", 140: "#D4B84A", 160: "#E09A52", 180: "#DA8593"}.get(
                tick, GRID
            )
            self.line(left - 5, y(tick), right + 5, y(tick), line_col, 0.7 if flag else 0.5)
            self.c.setDash()
            txt_col = {90: AMBER, 110: RED, 140: AMBER, 160: ORANGE, 180: RED}.get(tick, MUTED)
            self.text(
                left - (16 if daily else 10),
                y(tick) + 3,
                tick,
                8.2 if daily else 7.8,
                txt_col,
                flag,
                "right",
            )
        xs = (
            [(left + right) / 2]
            if len(data) == 1
            else [left + i * (right - left) / (len(data) - 1) for i in range(len(data))]
        )
        # Optional medication milestone vertical markers on daily overview
        if days and self.meds and self.meds.get("milestones"):
            for m in self.meds["milestones"]:
                try:
                    mday = date.fromisoformat(m["date"])
                except (KeyError, ValueError):
                    continue
                for idx, d in enumerate(days):
                    if d >= mday:
                        mx = xs[idx]
                        self.c.setDash(2, 2)
                        self.line(mx, top, mx, top + height, NAVY, 0.9)
                        self.c.setDash()
                        self.text(mx + 3, top + 9, m.get("label", "Med change"), 7.5, NAVY, True, limit=110)
                        break

        dense = len(data) > 12
        graders = (sys_grade, dia_grade)
        for j, color in enumerate([BLUE, TEAL]):
            for k in range(1, len(data)):
                self.line(
                    xs[k - 1],
                    y(data[k - 1][j]),
                    xs[k],
                    y(data[k][j]),
                    color,
                    (1.25 if dense else 1.7) if daily else 1.4,
                )
            for x, row in zip(xs, data):
                g = graders[j](row[j])
                pt_col = grade_color(g)
                radius = (2.1 if dense else 3.5) if daily else min(2.8, 155 / len(xs))
                self.dot(x, y(row[j]), pt_col, radius)
                if daily and not dense:
                    offset = -9 if ((row[0] >= row[1]) == (j == 0)) else 16
                    self.text(
                        x, y(row[j]) + offset, row[j], 9.8, pt_col, True, "center"
                    )
        if readings:
            for x, row in zip(xs, data):
                for j, v in enumerate(row):
                    if graders[j](v) == 3:
                        d_size = (3.6 if dense else 5.2) if daily else min(4.7, 224 / len(xs))
                        self.diamond(x, y(v), d_size)
        return xs

    def pulse_graph(self, avg_pulses, peak_pulses, top, height, left, right, days):
        all_p = [p for p in (*avg_pulses, *peak_pulses) if p is not None]
        if not all_p:
            return []
        lo = min(50, (min(all_p) // 10) * 10)
        hi = max(120, ((max(all_p) + 9) // 10) * 10)

        def y(v):
            return top + height * (hi - v) / (hi - lo)

        # Shade >100 bpm resting tachycardia zone softly
        if hi > 100:
            self.rect(left - 5, top, right - left + 10, y(100) - top, "#F9EFFB")
        ticks = [t for t in range(lo, hi + 1, 20)]
        if 100 not in ticks and lo <= 100 <= hi:
            ticks.append(100)
        for tick in sorted(ticks):
            flag = tick == 100
            if flag:
                self.c.setDash(3, 3)
            self.line(left - 5, y(tick), right + 5, y(tick), VIOLET if flag else GRID, 0.7 if flag else 0.5)
            self.c.setDash()
            self.text(left - 14, y(tick) + 3, tick, 8, VIOLET if flag else MUTED, flag, "right")
        xs = (
            [(left + right) / 2]
            if len(days) == 1
            else [left + i * (right - left) / (len(days) - 1) for i in range(len(days))]
        )
        dense = len(days) > 12
        # Peak pulse (lighter dashed) + Mean pulse (solid violet)
        for series, dashed, width, col in [
            (peak_pulses, True, 0.9, "#B085CC"),
            (avg_pulses, False, 1.4, VIOLET),
        ]:
            prev = None
            for x, p in zip(xs, series):
                if p is not None:
                    if prev is not None:
                        if dashed:
                            self.c.setDash(2, 2)
                        self.line(prev[0], y(prev[1]), x, y(p), col, width)
                        self.c.setDash()
                    self.dot(x, y(p), col, 1.7 if dense else 2.6)
                    prev = (x, p)
        return xs

    def auto_summary(self):
        """Build a concise 1-minute doctor summary from measurements when none is supplied."""
        if self.meds and self.meds.get("summary"):
            return self.meds["summary"]
        rows = self.rows
        peak = max(rows, key=lambda r: r.sys)
        g3 = sum(1 for r in rows if grade(r) == 3)
        g2 = sum(1 for r in rows if grade(r) == 2)
        avg_p = mean(r.pulse for r in rows)
        fast_p = sum(1 for r in rows if r.pulse is not None and r.pulse > 100)
        parts = [
            f"{len(rows)} home readings ({span(self.days)}): average {pair_text(rows)} mmHg, peak {pair_text(rows, True)} on {peak.day.strftime('%d.%m.%Y')}.",
            f"Grade 3 (>=180/110): {g3} readings; Grade 2 (160-179/100-109): {g2} readings.",
        ]
        if avg_p is not None:
            parts.append(f"Mean pulse {avg_p} bpm ({fast_p} readings above 100 bpm).")
        return " ".join(parts)

    def page_overview(self):
        """Page 1: Unified Doctor Summary — KPIs, 1-Minute Summary, Grade Bands, BP & Pulse Charts."""
        days = self.days
        rows = self.rows
        self.header(self.t("Blood pressure"), days, self.t("Visit summary"))

        # KPI bar
        self.rect(L, 92, R - L, 62)
        peak = max(rows, key=lambda r: r.sys)
        g3_count = sum(1 for r in rows if grade(r) == 3)
        g2_count = sum(1 for r in rows if grade(r) == 2)
        severe_count = sum(exceeds(r) for r in rows)
        cells = [
            (self.t("Average BP"), pair_text(rows), self.t("mmHg")),
            (self.t("Peak BP"), pair_text(rows, True), peak.day.strftime("%d.%m.%Y")),
            (self.t("Mean pulse"), mean(r.pulse for r in rows) or "—", self.t("bpm")),
            (
                self.t("Above threshold"),
                f"{severe_count} / {len(rows)}",
                f"G3: {g3_count} · G2: {g2_count}",
            ),
        ]
        for i, (label, v, unit) in enumerate(cells):
            x = L + i * (R - L) / 4
            if i:
                self.line(x, 100, x, 146)
            self.text(x + 11, 108, label, 9.2, MUTED, limit=113)
            self.text(
                x + 11,
                131,
                v,
                min(16.5, 107 / pdfmetrics.stringWidth(str(v), "Bold", 1)),
                RED if (i == 1 and exceeds(peak)) or (i == 3 and severe_count) else NAVY,
                True,
            )
            self.text(x + 11, 146, unit, 8.2, RED if (i == 3 and g3_count) else MUTED, False, limit=113)

        # "What to say in one minute" doctor summary card
        summary_lines = wrap_text(self.auto_summary(), R - L - 20, size=8.4, max_lines=4)
        card_h = 22 + 11.5 * len(summary_lines)
        self.rect(L, 160, R - L, card_h, "#F5F8FA")
        self.line(L, 160, L, 160 + card_h, TEAL, 2.2)
        self.text(L + 10, 173, "What to say in one minute", 9.2, NAVY, True)
        for li, line_txt in enumerate(summary_lines):
            self.text(L + 10, 185 + 11.5 * li, line_txt, 8.4, MUTED, False, limit=R - L - 18)

        leg_y = 160 + card_h + 15
        self.grade_legend(leg_y)
        dense = len(days) > 12
        indices = (
            sorted({round(i * (len(days) - 1) / 7) for i in range(8)})
            if dense
            else list(range(len(days)))
        )

        # Chart 1: Daily Average BP (full span, 1 dot/day)
        base1 = leg_y + 24
        self.line(L, base1, R, base1)
        self.text(L, base1 + 15, self.t("Daily average"), 11.5, NAVY, True, limit=350)
        self.text(R, base1 + 15, span(days), 8.5, MUTED, False, "right")
        xs1 = self.bp_graph(
            [pair(self.groups[d], False) for d in days],
            base1 + 26,
            102,
            L + 44,
            R - 18,
            daily=True,
            readings=False,
            days=days,
        )
        for idx in indices:
            x, d = xs1[idx], days[idx]
            self.text(x, base1 + 141, d.strftime("%d.%m"), 8.5, NAVY, True, "center")
            self.text(x, base1 + 152, f"n={len(self.groups[d])}", 7.5, MUTED, False, "center")

        # Chart 2: Daily Peak BP (full span, 1 dot/day)
        base2 = base1 + 162
        self.line(L, base2, R, base2)
        self.text(L, base2 + 15, self.t("Daily peak"), 11.5, NAVY, True, limit=350)
        self.text(R, base2 + 15, span(days), 8.5, MUTED, False, "right")
        xs2 = self.bp_graph(
            [pair(self.groups[d], True) for d in days],
            base2 + 26,
            102,
            L + 44,
            R - 18,
            daily=True,
            readings=True,
            days=days,
        )
        for idx in indices:
            x, d = xs2[idx], days[idx]
            self.text(x, base2 + 141, d.strftime("%d.%m"), 8.5, NAVY, True, "center")
            self.text(
                x,
                base2 + 152,
                max(self.groups[d], key=lambda r: r.sys).time or "—",
                7.5,
                MUTED,
                False,
                "center",
            )

        # Chart 3: Dedicated Pulse Trend (full span, 1 dot/day — mean solid, peak dashed)
        base3 = base2 + 162
        self.line(L, base3, R, base3)
        self.text(L, base3 + 15, self.t("Pulse") + " (mean & peak)", 11.5, NAVY, True, limit=300)
        self.text(R, base3 + 15, self.t("bpm") + " · dashed = 100 bpm", 8.2, VIOLET, False, "right")
        avg_p = [pulse_stat(self.groups[d], False) for d in days]
        peak_p = [pulse_stat(self.groups[d], True) for d in days]
        pulse_h = max(62, min(88, 756 - (base3 + 24)))
        if any(p is not None for p in avg_p):
            xs3 = self.pulse_graph(avg_p, peak_p, base3 + 24, pulse_h, L + 44, R - 18, days)
            for idx in indices:
                self.text(xs3[idx], base3 + 24 + pulse_h + 12, days[idx].strftime("%d.%m"), 8, MUTED, False, "center")
        else:
            self.text(L + 44, base3 + 55, "—", 10, MUTED)

        # Emergency callout strip
        self.rect(L, 774, R - L, 20, "#FCE8EC")
        self.text(
            L + 8,
            787,
            "Grade 3 (≥180/110): seek urgent care / call ambulance if with chest pain, breathlessness, or neuro symptoms.",
            8.0,
            RED,
            True,
            limit=R - L - 16,
        )
        self.finish()

    def recent_chart(self, days, top, bottom):
        """One reading-by-reading chart for the recent days, with a pulse strip below it.

        Each column is one reading in file order at equal spacing. Vertical lines separate
        the days, and a summary strip above the chart gives each day's mean, peak, average
        pulse and above-threshold count.
        """
        group_rows = [(d, r) for d in days for r in self.groups[d]]
        rows = [r for _, r in group_rows]
        left, right = L + 35, R - 16

        # Per-day summary strip
        strip_h = 44
        gap = 6
        box_w = (R - L - gap * (len(days) - 1)) / len(days)
        for i, d in enumerate(days):
            group = self.groups[d]
            count = sum(exceeds(r) for r in group)
            bx = L + i * (box_w + gap)
            self.rect(bx, top, box_w, strip_h, "#FCE8EC" if count else "#F1F6F9")
            self.text(bx + 6, top + 12, d.strftime("%d.%m.%Y"), 8.6, NAVY, True, limit=box_w - 60)
            self.text(
                bx + box_w - 6,
                top + 12,
                f"{count}/{len(group)}",
                8.2,
                RED if count else MUTED,
                bool(count),
                "right",
                limit=50,
            )
            peak = max(group, key=lambda r: r.sys)
            self.text(
                bx + 6,
                top + 25,
                self.t("Mean") + " " + pair_text(group) + " · " + self.t("Peak") + " " + pair_text(group, True),
                7.4,
                RED if exceeds(peak) else NAVY,
                False,
                limit=box_w - 12,
            )
            self.text(
                bx + 6,
                top + 36,
                self.t("Avg pulse") + " " + str(mean(r.pulse for r in group) or "—"),
                7.4,
                VIOLET,
                False,
                limit=box_w - 12,
            )

        # Blood pressure chart
        chart_top = top + strip_h + 26
        avail = bottom - chart_top
        bp_h = avail * 0.52
        xs = self.bp_graph([(r.sys, r.dia) for r in rows], chart_top, bp_h, left, right, daily=True)

        # Time and condition labels under each reading
        label_y = chart_top + bp_h + 14
        step = max(1, round(len(rows) / 16))
        for k in range(0, len(rows), step):
            self.text(xs[k], label_y, rows[k].time or "—", 7.4, NAVY, False, "center")
            tag = short_tag(rows[k])
            if tag:
                self.text(xs[k], label_y + 9, tag, 6.6, MUTED, False, "center", limit=64)

        # Pulse strip under the labels, sharing the same x positions
        pulse_top = label_y + 26
        self.text(L, pulse_top - 4, self.t("Pulse"), 8.6, VIOLET, True, limit=120)
        self.text(R, pulse_top - 4, self.t("bpm") + " · dashed = 100 bpm", 7.4, VIOLET, False, "right")
        pulse_h = max(40, bottom - pulse_top - 8)
        pulses = [r.pulse for r in rows]
        if any(p is not None for p in pulses):
            pxs = self.pulse_graph(pulses, [None] * len(pulses), pulse_top + 4, pulse_h, left, right, rows)
            lo = min(50, (min(p for p in pulses if p is not None) // 10) * 10)
            hi = max(120, ((max(p for p in pulses if p is not None) + 9) // 10) * 10)
            if len(rows) <= 16:
                for x, p in zip(pxs, pulses):
                    if p is not None:
                        py = pulse_top + 4 + pulse_h * (hi - p) / (hi - lo)
                        self.text(x, py - 5, p, 7.6, VIOLET, True, "center")
        else:
            self.text(left, pulse_top + 20, "—", 10, MUTED)

        # Day separators and date labels across both charts
        start = 0
        for d in days:
            n = len(self.groups[d])
            if start:
                sx = (xs[start - 1] + xs[start]) / 2
                self.line(sx, chart_top - 6, sx, bottom - 4, "#9FB3C2", 0.8)
            mid = (xs[start] + xs[start + n - 1]) / 2
            self.text(mid, chart_top - 9, d.strftime("%d.%m"), 8.2, NAVY, True, "center")
            start += n

    def page_recent_and_meds(self):
        """Page 2: Recent 3-4 Days Detail Charts + Medication Plan & Doctor Summary Note."""
        days = self.days[-4:]
        rows = [r for d in days for r in self.groups[d]]
        total = sum(exceeds(r) for r in rows)
        self.text(L, 31, self.t("HOME READINGS"), 9, TEAL, True, limit=250)
        if self.demo:
            self.text(R, 31, self.t("SYNTHETIC EXAMPLE"), 9, GOLD, True, "right", limit=255)
        self.text(L, 58, self.t("Blood pressure") + " — Recent days", 19, NAVY, True, limit=393)
        self.text(L, 75, span(days), 10, MUTED)
        notice = self.t("Above threshold")
        self.rect(R - 116, 40, 116, 42, "#FCE8EC" if total else "#F1F6F9")
        self.text(R - 58, 58, f"{total} / {len(rows)}", 14.5, RED if total else NAVY, True, "center")
        self.text(R - 58, 73, notice, 8.5, RED if total else MUTED, True, "center", limit=108)

        self.grade_legend(96)

        has_meds = bool(self.meds and (self.meds.get("items") or self.meds.get("profile")))
        detail_bottom = 595 if has_meds else 760
        self.recent_chart(days, 122, detail_bottom)

        if has_meds:
            med_top = 608
            med_h = 160
            profile = self.meds.get("profile", [])
            items = self.meds.get("items", [])
            if profile:
                left_w = 162
                right_x = L + left_w + 10
                right_w = R - right_x
                self.rect(L, med_top, left_w, med_h, "#F5F8FA")
                self.line(L, med_top, L + left_w, med_top, NAVY, 1.0)
                self.text(L + 10, med_top + 17, "About me", 10.5, NAVY, True, limit=left_w - 16)
                py = med_top + 34
                for badge in profile[:6]:
                    self.rect(L + 10, py - 9, left_w - 20, 14, "#E6EEF4")
                    self.text(L + 15, py + 1, str(badge), 8.0, NAVY, False, limit=left_w - 28)
                    py += 19
                self.rect(right_x, med_top, right_w, med_h, "#F5F8FA")
                self.line(right_x, med_top, R, med_top, NAVY, 1.0)
                self.text(
                    right_x + 10,
                    med_top + 17,
                    "What I take (Medication plan)",
                    10.5,
                    NAVY,
                    True,
                    limit=right_w - 16,
                )
                cy = med_top + 35
                for item in items[:7]:
                    parts = [
                        item.get("name", ""),
                        item.get("dose", ""),
                        f"from {item['since']}" if item.get("since") else "",
                        item.get("notes", ""),
                    ]
                    line_txt = " · ".join(p for p in parts if p)
                    self.dot(right_x + 13, cy - 3, TEAL, 2.1)
                    self.text(right_x + 20, cy, line_txt, 8.2, NAVY, False, limit=right_w - 26)
                    cy += 17
            else:
                self.rect(L, med_top, R - L, med_h, "#F5F8FA")
                self.line(L, med_top, R, med_top, NAVY, 1.0)
                self.text(L + 10, med_top + 18, "What I take (Medication plan)", 11, NAVY, True)
                cy = med_top + 36
                for item in items[:7]:
                    parts = [
                        item.get("timing", ""),
                        item.get("name", ""),
                        item.get("dose", ""),
                        f"(since {item['since']})" if item.get("since") else "",
                        item.get("notes", ""),
                    ]
                    line_txt = " · ".join(p for p in parts if p)
                    self.dot(L + 14, cy - 3, TEAL, 2.2)
                    self.text(L + 22, cy, line_txt, 8.6, NAVY, False, limit=R - L - 30)
                    cy += 17

        self.text(
            L,
            780,
            self.t("Shading marks systolic above 180. Diamonds mark values above AHA adult thresholds."),
            8.0,
            MUTED,
        )
        self.text(
            L,
            792,
            self.t("Entry order, equal spacing. Selected times only. Dash = missing. Pulse in bpm."),
            8.0,
            MUTED,
        )
        self.finish()

    def page_appointment(self):
        """Page 3 (when points or day_to_day exist): For the next appointment."""
        points = self.meds.get("points", []) if self.meds else []
        day_to_day = self.meds.get("day_to_day", []) if self.meds else []
        checks = self.labs.get("checks", []) if self.labs else []
        if not (points or day_to_day):
            return
        self.text(L, 31, "FOR THE NEXT APPOINTMENT", 9, TEAL, True, limit=250)
        if self.demo:
            self.text(R, 31, self.t("SYNTHETIC EXAMPLE"), 9, GOLD, True, "right", limit=255)
        self.text(L, 58, "Points to raise, most pressing first", 18.5, NAVY, True, limit=420)
        self.text(L, 76, "What the readings show, what to ask, and day-to-day reminders.", 9.5, MUTED)

        y = 96
        if points:
            self.line(L, y, R, y, NAVY, 0.9)
            y += 14
            compact = len(points) > 5
            for idx, pt in enumerate(points[:8], 1):
                if y > 475:
                    break
                self.dot(L + 8, y - 3, NAVY, 6.2 if compact else 7.0)
                self.text(L + 8, y, str(idx), 7.5 if compact else 8.0, "#FFFFFF", True, "center", limit=14)
                self.text(L + 22, y, str(pt.get("title", "")), 9.2 if compact else 10, NAVY, True, limit=R - L - 26)
                y += 11 if compact else 13
                if pt.get("detail"):
                    for dl in wrap_text(str(pt["detail"]), R - L - 28, size=7.8 if compact else 8.4, max_lines=2 if compact else 3):
                        self.text(L + 22, y, dl, 7.8 if compact else 8.4, MUTED, limit=R - L - 26)
                        y += 9.8 if compact else 11
                if pt.get("ask"):
                    for al in wrap_text("Ask: " + str(pt["ask"]), R - L - 28, size=7.8 if compact else 8.4, bold=True, max_lines=2):
                        self.text(L + 22, y, al, 7.8 if compact else 8.4, TEAL, True, limit=R - L - 26)
                        y += 9.8 if compact else 11
                y += 5 if compact else 8

        box_y = max(y + 4, 492)
        box_h = 200
        half_w = (R - L - 12) / 2
        if checks:
            self.rect(L, box_y, half_w, box_h, "#F5F8FA")
            self.line(L, box_y, L + half_w, box_y, NAVY, 0.9)
            self.text(L + 10, box_y + 17, "Checks: done & still open", 10, NAVY, True, limit=half_w - 16)
            cy = box_y + 34
            for chk in checks[:7]:
                if cy > box_y + box_h - 16:
                    break
                done = bool(chk.get("done"))
                self.rect(L + 10, cy - 8, 8.5, 8.5, GREEN if done else "#DCE6EE")
                if done:
                    self.text(L + 14.2, cy - 0.8, "✓", 7.5, "#FFFFFF", True, "center", limit=10)
                lbl = str(chk.get("name", ""))
                if chk.get("date"):
                    lbl += f" ({chk['date']})"
                if chk.get("result") and chk["result"].lower() != "open":
                    lbl += f" — {chk['result']}"
                for cl in wrap_text(lbl, half_w - 32, size=8.0, max_lines=2):
                    self.text(L + 24, cy, cl, 8.0, NAVY if done else MUTED, done, limit=half_w - 28)
                    cy += 10
                cy += 5

        if day_to_day:
            rx = L + half_w + 12 if checks else L
            rw = half_w if checks else (R - L)
            self.rect(rx, box_y, rw, box_h, "#F5F8FA")
            self.line(rx, box_y, rx + rw, box_y, NAVY, 0.9)
            self.text(rx + 10, box_y + 17, "Day to day", 10, NAVY, True, limit=rw - 16)
            dy = box_y + 34
            for tip in day_to_day[:7]:
                if dy > box_y + box_h - 14:
                    break
                self.dot(rx + 13, dy - 3, TEAL, 2.0)
                for tl in wrap_text(str(tip), rw - 28, size=8.0, max_lines=3):
                    self.text(rx + 21, dy, tl, 8.0, NAVY, False, limit=rw - 24)
                    dy += 10.5
                dy += 5

        em_y = 706
        self.rect(L, em_y, R - L, 76, "#FCE8EC")
        self.line(L, em_y, R, em_y, RED, 1.2)
        self.text(
            L + 10,
            em_y + 16,
            "!  Call emergency services / ambulance instead of waiting if any of these appear:",
            9.2,
            RED,
            True,
            limit=R - L - 20,
        )
        symptoms = [
            "Chest pain or pressure",
            "Breathlessness",
            "Sudden severe headache",
            "Vision changes",
            "Confusion or fainting",
            "Weakness, numbness or trouble speaking",
            "Racing/irregular heartbeat with dizziness",
            "Swelling of lips/tongue/face",
        ]
        sy = em_y + 33
        for row_items in (symptoms[:4], symptoms[4:]):
            sx = L + 10
            for item in row_items:
                w = pdfmetrics.stringWidth(item, "Book", 7.8) + 12
                if sx + w > R - 6:
                    break
                self.rect(sx, sy - 9, w, 14, "#FFFFFF")
                self.text(sx + 6, sy + 1, item, 7.8, NAVY, False, limit=w - 8)
                sx += w + 6
            sy += 20
        self.finish()

    def table(self):
        has_notes = any(r.notes for r in self.rows)
        if has_notes:
            names = [
                self.t("No."),
                self.t("Date"),
                self.t("Time"),
                self.t("Sys"),
                self.t("Dia"),
                self.t("Pulse"),
                self.t("Arm"),
                "Conditions / Notes",
            ]
            cols = [L + 16, L + 64, L + 114, L + 150, L + 182, L + 216, L + 252, L + 282]
            widths = [26, 62, 42, 34, 34, 38, 40, R - (L + 286)]
        else:
            names = [
                self.t("No."),
                self.t("Date"),
                self.t("Time"),
                self.t("Sys"),
                self.t("Dia"),
                self.t("Pulse"),
                self.t("Arm"),
            ]
            cols = [L + 22, L + 113, L + 202, L + 275, L + 335, L + 408, L + 483]
            widths = [39, 93, 76, 59, 53, 70, 69]
        arms = {
            "left": self.t("Left"),
            "right": self.t("Right"),
            "unknown": "—",
        }
        entries = sorted(enumerate(self.rows, 1), key=lambda p: p[1].day)
        milestones = []
        if self.meds and self.meds.get("milestones"):
            for m in self.meds["milestones"]:
                try:
                    mday = date.fromisoformat(m["date"])
                except (KeyError, ValueError):
                    continue
                mtime = str(m.get("after_time", "")).strip()
                banner = str(m.get("table_note") or m.get("label") or "Medication change").strip()
                milestones.append((mday, mtime, banner, False))
        slots = []
        for num, r in entries:
            for mi, (mday, mtime, banner, placed) in enumerate(milestones):
                if not placed and (
                    r.day > mday or (r.day == mday and (not mtime or (r.time and r.time > mtime)))
                ):
                    slots.append(("milestone", banner, r.day))
                    milestones[mi] = (mday, mtime, banner, True)
            slots.append(("row", (num, r), r.day))

        for chunk in batches(slots, 30):
            chunk_days = [s[2] for s in chunk]
            self.header(
                self.t("Measurements"),
                [chunk_days[0], chunk_days[-1]],
                self.t("Appendix"),
            )
            self.text(R, 82, self.t("mmHg  /  bpm"), 9, MUTED, False, "right")
            # Compact grade color legend above the table
            for lx, fg, lbl in [
                (L, GREEN, "<140/90 Normal"),
                (L + 92, AMBER, "140–159/90–99 Grade 1"),
                (L + 224, ORANGE, "160–179/100–109 Grade 2"),
                (L + 370, RED, "≥180/110 Grade 3"),
            ]:
                self.dot(lx + 3, 92, fg, 2.5)
                self.text(lx + 9, 95, lbl, 7.8, fg, True, limit=145)
            self.rect(L, 102, R - L, 24, NAVY)
            for i, (x, label, width) in enumerate(zip(cols, names, widths)):
                al = "left" if (has_notes and i == 7) else "center"
                self.text(x, 118, label, 9.2 if has_notes else 10, "#FFFFFF", True, al, limit=width)
            page_records = []
            for j, (kind, payload, _) in enumerate(chunk):
                y = 126 + 22 * j
                if kind == "milestone":
                    self.rect(L, y, R - L, 22, "#E4ECF2")
                    self.line(L, y, R, y, NAVY, 0.8)
                    self.text(L + 8, y + 14.5, payload, 8.2, NAVY, True, "left", limit=R - L - 16)
                    continue
                num, r = payload
                g = grade(r)
                if g == 3:
                    self.rect(L, y, R - L, 22, "#FCE8EC")
                elif g == 2:
                    self.rect(L, y, R - L, 22, "#FEF0E1")
                elif g == 1:
                    self.rect(L, y, R - L, 22, "#FEF9E7")
                elif j % 2 == 0:
                    self.rect(L, y, R - L, 22, "#EEF8F1")
                values = [
                    num,
                    r.day.strftime("%d.%m.%Y"),
                    r.time or "—",
                    r.sys,
                    r.dia,
                    r.pulse or "—",
                    arms[r.arm],
                ]
                if has_notes:
                    note_display = r.notes or "—"
                    if len(note_display) > 58:
                        note_display = note_display[:57].rstrip() + "…"
                    values.append(note_display)
                gcol = grade_color(g)
                for i, (x, v, width) in enumerate(zip(cols, values, widths)):
                    col = {3: gcol, 4: gcol, 5: VIOLET, 7: MUTED}.get(i, NAVY)
                    al = "left" if (has_notes and i == 7) else "center"
                    sz = 7.8 if (has_notes and i == 7) else (9.0 if has_notes else 10)
                    self.text(x, y + 15, v, sz, col, i in (3, 4), al, limit=width)
                rec = list(map(str, values))
                self.expected.append(rec)
                page_records.append(rec)
            self.table_pages.append(page_records)
            self.finish()

    def page_labs_and_checks(self):
        """Page 3 (when --labs supplied): Blood tests, urine, ECG, checks done/open, and evidence links."""
        if not self.labs:
            return
        self.text(L, 31, "DIAGNOSTICS & EVIDENCE", 9, TEAL, True, limit=250)
        if self.demo:
            self.text(R, 31, self.t("SYNTHETIC EXAMPLE"), 9, GOLD, True, "right", limit=255)
        self.text(L, 58, "Labs, Urine & ECG", 19, NAVY, True, limit=393)
        sub = f"Panel date: {self.labs['panelDate']}" if self.labs.get("panelDate") else "Tracked checks and analyses"
        if self.labs.get("evidence"):
            sub += f"  ·  Source: {self.labs['evidence']}"
        self.text(L, 76, sub, 9.5, MUTED, limit=R - L)

        y = 104
        markers = self.labs.get("markers", [])
        if markers:
            self.line(L, y, R, y, NAVY, 0.9)
            self.text(L, y + 18, "Blood & lab values vs. reference range", 11.5, NAVY, True)
            self.dot(R - 140, y + 15, BLUE, 3.0)
            self.text(R - 133, y + 18, "In range", 8, MUTED)
            self.dot(R - 72, y + 15, ORANGE, 3.0)
            self.text(R - 65, y + 18, "Out of range", 8, ORANGE, True)
            y += 34
            bar_x, bar_w = L + 155, 195
            for m in markers[:10]:
                name = str(m.get("name", ""))
                subtitle = str(m.get("subtitle", ""))
                val = m.get("value")
                unit = str(m.get("unit", ""))
                lo = m.get("low")
                hi = m.get("high")
                status = str(m.get("status", "ok")).lower()
                in_range = status == "ok"
                self.text(L, y, name, 9.5, NAVY, True, limit=145)
                if subtitle:
                    self.text(L, y + 11, subtitle, 7.8, MUTED, limit=145)
                # Visual range bar
                self.rect(bar_x, y - 5, bar_w, 5, "#E3ECF2")
                if isinstance(lo, (int, float)) and isinstance(hi, (int, float)) and hi > lo:
                    span_lo = lo - 0.35 * (hi - lo)
                    span_hi = hi + 0.35 * (hi - lo)
                    def pos(v):
                        frac = max(0.0, min(1.0, (v - span_lo) / (span_hi - span_lo)))
                        return bar_x + frac * bar_w
                    self.rect(pos(lo), y - 5, pos(hi) - pos(lo), 5, "#BDD7EE")
                    if isinstance(val, (int, float)):
                        self.dot(pos(val), y - 2.5, NAVY if in_range else ORANGE, 3.6)
                val_txt = f"{val} {unit}".strip()
                self.text(bar_x + bar_w + 14, y, val_txt, 9.5, NAVY if in_range else ORANGE, True, limit=155)
                ref_txt = f"Ref: {lo}–{hi}" if (lo is not None and hi is not None) else ""
                if m.get("date"):
                    ref_txt = (ref_txt + f" · {m['date']}").strip(" ·")
                self.text(bar_x + bar_w + 14, y + 11, ref_txt, 7.8, MUTED, limit=160)
                y += 32

        has_appt_page = bool(self.meds and (self.meds.get("points") or self.meds.get("day_to_day")))
        checks = self.labs.get("checks", []) if self.labs else []
        if checks and not has_appt_page:
            y += 10
            self.line(L, y, R, y, NAVY, 0.9)
            self.text(L, y + 18, "Checks: done & still open (ECG, urine, follow-ups)", 11.5, NAVY, True)
            y += 34
            for chk in checks[:10]:
                done = bool(chk.get("done"))
                self.rect(L, y - 8, 9, 9, GREEN if done else "#E3ECF2")
                if done:
                    self.text(L + 4.5, y - 0.5, "✓", 8, "#FFFFFF", True, "center", limit=10)
                title = str(chk.get("name", ""))
                meta_parts = [chk.get("date", ""), chk.get("result", ""), chk.get("evidence", "")]
                meta = " · ".join(str(p) for p in meta_parts if p)
                self.text(L + 16, y, title, 9.5, NAVY, True, limit=R - L - 20)
                if meta:
                    self.text(L + 16, y + 11, meta, 8.0, MUTED, limit=R - L - 20)
                y += 26

        footer_note = (self.meds.get("footer_note") if self.meds else "") or (
            "All original photos, lab PDFs, and chat messages are archived in the person's evidence/ folder for verification."
        )
        fy = 758
        for fl in wrap_text(footer_note, R - L, size=8.0, max_lines=3):
            self.text(L, fy, fl, 8.0, MUTED, limit=R - L)
            fy += 11
        self.finish()

    def render(self):
        self.expected = []
        self.table_pages = []
        self.page_overview()
        self.page_recent_and_meds()
        self.page_appointment()
        self.page_labs_and_checks()
        self.table()
        self.c.save()


def verify(path, table_pages):
    pdf = PdfReader(str(path), strict=True)
    if len(pdf.pages) < 3 or not pdf.pages[0].extract_text().strip():
        raise ValueError("report validation failed")
    for page, records in zip(list(pdf.pages)[-len(table_pages) :], table_pages, strict=True):
        tokens = []

        def visual_text(op, args, *_):
            if op == b"BDC" and len(args) > 1 and isinstance(args[1], dict):
                tokens.extend(str(args[1].get("/ActualText", "")).split())

        page.extract_text(
            visitor_text=lambda value, *_: tokens.extend(value.split()),
            visitor_operand_before=visual_text,
        )
        cursor = 0
        for record in records:
            row_tokens = [tok for v in record for tok in v.split()]
            found = False
            for i in range(cursor, len(tokens) - len(row_tokens) + 1):
                if tokens[i : i + len(row_tokens)] == row_tokens:
                    cursor = i + len(row_tokens)
                    found = True
                    break
            if not found:
                raise ValueError("table validation failed")


def generate(source, out, languages, demo=False, *, days=None, since=None, meds=None, labs=None):
    languages = locales.normalized(list(languages))
    for language in languages:
        locales.pack(language)
    rows = read(source)
    if not rows:
        raise ValueError("empty diary")
    if since is not None:
        cutoff = date.fromisoformat(since) if isinstance(since, str) else since
        rows = [r for r in rows if r.day >= cutoff]
    if days is not None:
        if days < 1:
            raise ValueError("days must be at least 1")
        latest = max(r.day for r in rows) if rows else None
        if latest is not None:
            cutoff = latest - timedelta(days=days - 1)
            rows = [r for r in rows if r.day >= cutoff]
    if not rows:
        raise ValueError("no readings match the requested date range")
    if out.exists() or out.is_symlink():
        raise ValueError("choose a new output directory")
    med_plan = load_medications(Path(meds)) if meds else None
    lab_data = load_labs(Path(labs)) if labs else None
    fonts()
    out.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    files = []
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        for lang in dict.fromkeys(languages):
            name = f"report-{lang}.pdf"
            target = Path(tmp) / name
            doc = Document(target, rows, lang, demo, meds=med_plan, labs=lab_data)
            doc.render()
            target.chmod(0o600)
            verify(target, doc.table_pages)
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
    parser.add_argument("--days", type=int, help="include only the most recent N calendar days")
    parser.add_argument("--since", metavar="YYYY-MM-DD", help="include readings on or after date")
    parser.add_argument("--meds", type=Path, help="optional medication plan JSON or Markdown file")
    parser.add_argument("--labs", type=Path, help="optional blood/urine/ECG labs & checks JSON file")
    parser.add_argument("--demo", action="store_true", help="mark synthetic example pages")
    args = parser.parse_args()
    try:
        print(
            json.dumps(
                generate(
                    args.csv,
                    args.out,
                    locales.resolve(args.lang),
                    args.demo,
                    days=args.days,
                    since=args.since,
                    meds=args.meds,
                    labs=args.labs,
                )
            )
        )
    except (ValueError, OSError, csv.Error) as exc:
        parser.exit(2, f"Could not generate report: {exc}\n")
