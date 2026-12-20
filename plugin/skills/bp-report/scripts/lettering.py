"""Shape labels that need more than the standard Latin/Cyrillic text fonts."""

import os
import shutil
import subprocess
import sys
import unicodedata
from functools import lru_cache
from itertools import groupby
from pathlib import Path

import uharfbuzz as hb
from bidi import algorithm as bidi
from fontTools.pens.basePen import BasePen
from reportlab.pdfbase import pdfmetrics


def native(text, name):
    cmap = pdfmetrics.getFont(name).face.charToGlyph
    return all(
        ord(c) in cmap
        and (ord(c) < 0x530 or 0x2000 <= ord(c) <= 0x22FF)
        and not unicodedata.combining(c)
        for c in text
    )


def candidates(language, bold):
    explicit = os.environ.get("PRESSURE_DIARY_FONT")
    if explicit:
        yield Path(explicit).expanduser()
    if shutil.which("fc-match"):
        result = subprocess.run(
            [
                "fc-match",
                "-s",
                "-f",
                "%{file}\\n",
                f"sans:lang={language}:weight={'bold' if bold else 'regular'}",
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
        yield from map(Path, result.stdout.splitlines())
    if sys.platform == "darwin":
        dirs = [
            Path("/System/Library/Fonts"),
            Path("/Library/Fonts"),
            Path.home() / "Library/Fonts",
        ]
    elif os.name == "nt":
        dirs = [Path(os.getenv("WINDIR", "C:/Windows")) / "Fonts"]
    else:
        dirs = [
            Path("/usr/share/fonts"),
            Path("/usr/local/share/fonts"),
            Path.home() / ".local/share/fonts",
        ]
    for folder in dirs:
        yield from sorted(folder.rglob("*.[ot]t[fc]"))


@lru_cache(maxsize=16)
def font_paths(language, bold):
    return tuple(dict.fromkeys(candidates(language, bold)))


@lru_cache(maxsize=128)
def face_for(language, bold, chars):
    for path in font_paths(language, bold):
        if not path.is_file() or "emoji" in path.name.lower():
            continue
        try:
            blob = hb.Blob.from_file_path(str(path))
            for i in range(hb.Face(blob).count):
                face = hb.Face(blob, i)
                points = face.unicodes
                if all(cp in points for cp in chars):
                    return hb.Font(face)
        except (OSError, RuntimeError, ValueError):
            continue
    raise ValueError(
        f"No font covers this {language} label. Set PRESSURE_DIARY_FONT to a matching local .ttf, .ttc or .otf file."
    )


def runs(text):
    # Reorder visual runs, leaving each one in logical order for HarfBuzz.
    data = bidi.get_empty_storage()
    data["base_level"] = bidi.get_base_level(text)
    data["base_dir"] = ("L", "R")[data["base_level"]]
    bidi.get_embedding_levels(text, data)
    bidi.explicit_embed_and_overrides(data)
    bidi.resolve_weak_types(data)
    bidi.resolve_neutral_types(data, False)
    bidi.resolve_implicit_levels(data, False)
    bidi.reorder_resolved_levels(data, False)
    for level, group in groupby(data["chars"], key=lambda entry: entry["level"]):
        part = "".join(entry["ch"] for entry in group)
        yield (part[::-1], "rtl") if level % 2 else (part, "ltr")


class Outline(BasePen):
    def __init__(self, path):
        super().__init__(None)
        self.path = path

    def _moveTo(self, p):
        self.path.moveTo(*p)

    def _lineTo(self, p):
        self.path.lineTo(*p)

    def _curveToOne(self, a, b, c):
        self.path.curveTo(*a, *b, *c)

    def _closePath(self):
        self.path.close()


def shaped(text, language, bold):
    glyphs = []
    x = 0
    for part, direction in runs(text):
        chars = frozenset(ord(c) for c in part if unicodedata.category(c) != "Cf")
        font = face_for(language, bold, chars)
        buf = hb.Buffer()
        buf.add_str(part)
        buf.guess_segment_properties()
        buf.language = language
        buf.direction = direction
        hb.shape(font, buf)
        em = font.face.upem
        for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
            if not info.codepoint:
                raise ValueError(f"Missing glyph in {language} label")
            glyphs.append((font, info.codepoint, x + pos.x_offset / em, pos.y_offset / em))
            x += pos.x_advance / em
    return x, glyphs


def draw(canvas, text, language, x, y, size, bold, align, max_width):
    """Preserve native PDF text for numbers and basic scripts. Fit each label in its column."""
    name = "Bold" if bold else "Book"
    if native(text, name):
        width = pdfmetrics.stringWidth(text, name, 1)
        glyphs = None
    else:
        width, glyphs = shaped(text, language, bold)
    fitted = min(size, max_width / max(width, 0.001))
    if fitted < min(7, size):
        raise ValueError(f"Shorten this {language} label to fit the report: {text}")
    canvas.setFont(name, fitted)
    if glyphs is None:
        {
            "left": canvas.drawString,
            "center": canvas.drawCentredString,
            "right": canvas.drawRightString,
        }[align](x, y, text)
        return
    x -= width * fitted * {"left": 0, "center": 0.5, "right": 1}[align]
    # PDF readers can expose the logical string even when the visible glyphs are paths.
    canvas.addLiteral("/Span << /ActualText <FEFF" + text.encode("utf-16-be").hex() + "> >> BDC")
    for font, gid, dx, dy in glyphs:
        canvas.saveState()
        canvas.translate(x + dx * fitted, y + dy * fitted)
        factor = fitted / font.face.upem
        canvas.scale(factor, factor)
        path = canvas.beginPath()
        font.draw_glyph_with_pen(gid, Outline(path))
        canvas.drawPath(path, stroke=0, fill=1, fillMode=1)
        canvas.restoreState()
    canvas.addLiteral("EMC")
