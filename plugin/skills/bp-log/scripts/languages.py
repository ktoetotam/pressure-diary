"""Manage local preferences and translated labels without reading any diary."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import unicodedata
from pathlib import Path

BUILTIN = ("en", "ru", "bg", "de", "ar", "ja")
BUNDLED = Path(__file__).resolve().parents[1] / "locales"
QUESTION = "Which language or languages should I use for your reports?"
NAMES = {
    "german": "de",
    "deutsch": "de",
    "arabic": "ar",
    "العربية": "ar",
    "japanese": "ja",
    "日本語": "ja",
    "english": "en",
    "russian": "ru",
    "русский": "ru",
    "bulgarian": "bg",
    "български": "bg",
}


def config_dir():
    override = os.getenv("PRESSURE_DIARY_CONFIG_DIR")
    if override:
        folder = Path(override).expanduser()
        if not folder.is_absolute():
            raise ValueError("PRESSURE_DIARY_CONFIG_DIR must be absolute")
        return folder
    return Path.home() / ".config" / "pressure-diary"


def tag(raw):
    if not isinstance(raw, str):
        raise ValueError("expected a language tag")
    value = raw.strip().lower().replace("_", "-")
    value = NAMES.get(value, value)
    if len(value) > 63 or not re.fullmatch(r"[a-z]{2,8}(?:-[a-z0-9]{1,8})*", value):
        raise ValueError("use a language tag such as en, de, zh-Hant or pt-BR")
    return value


def normalized(values):
    if not isinstance(values, list) or not values:
        raise ValueError("provide at least one language")
    return list(dict.fromkeys(tag(item) for item in values))


def write_json(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=path.parent, mode="w", encoding="utf-8", delete=False
    ) as f:
        tmp = Path(f.name)
        try:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.close()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def preference():
    path = config_dir() / "languages.json"
    if not path.exists():
        return []
    return normalized(json.loads(path.read_text(encoding="utf-8")))


def template():
    return json.loads((BUNDLED / "en.json").read_text(encoding="utf-8"))


def validate(labels):
    base = template()
    if not isinstance(labels, dict) or set(labels) != set(base):
        missing = sorted(set(base) - set(labels)) if isinstance(labels, dict) else list(base)
        raise ValueError(f"expected exactly the template keys. Missing: {missing}")
    for key, value in labels.items():
        if (
            not isinstance(value, str)
            or not value.strip()
            or len(value) > 300
            or any(
                unicodedata.category(c) in {"Cc", "Cs", "Zl", "Zp"}
                or unicodedata.bidirectional(c)
                in {"LRE", "LRO", "RLE", "RLO", "PDF", "RLI", "LRI", "FSI", "PDI"}
                for c in value
            )
        ):
            raise ValueError(f"invalid label for {key}")
        if sorted(re.findall(r"[0-9]+", key)) != sorted(re.findall(r"\d+", value)):
            raise ValueError(f"preserve the numbers in {key}")
        if ">" in key and (
            sorted(re.findall(r">\s*(\d+)", value)) != ["120", "180"]
            or any(c in value for c in "≥<=")
        ):
            raise ValueError("keep the exact comparisons > 180 and > 120")
    return labels


def pack(code):
    code = tag(code)
    path = (BUNDLED if code in BUILTIN else config_dir() / "locales") / (code + ".json")
    if not path.is_file():
        raise ValueError(
            f"Missing labels for {code}. Ask your agent to translate the template, then use languages.py install {code}."
        )
    return validate(json.loads(path.read_text(encoding="utf-8")))


def install(code, labels):
    code = tag(code)
    if code in BUILTIN:
        raise ValueError("bundled languages cannot be replaced. Use a regional tag instead")
    write_json(config_dir() / "locales" / (code + ".json"), validate(labels))


def save(codes):
    codes = normalized(codes)
    for code in codes:
        pack(code)
    write_json(config_dir() / "languages.json", codes)
    return codes


def status():
    prefs = preference()
    folder = config_dir() / "locales"
    available = sorted(
        {
            *BUILTIN,
            *(p.stem for p in folder.glob("*.json") if re.fullmatch("[a-z][a-z0-9-]+", p.stem)),
        }
    )
    return {"languages": prefs, "available": available, "question": None if prefs else QUESTION}


def choose():
    print(
        QUESTION
        + " Use one or more tags, e.g. en or en de. Installed: "
        + ", ".join(status()["available"]),
        file=sys.stderr,
    )
    raw = sys.stdin.readline().strip()
    if not raw:
        raise ValueError("no selection made. Run again to choose a language")
    return save(re.split(r"[,\s]+", raw))


def resolve(override=None):
    if override:
        return normalized(override)
    saved = preference()
    if saved:
        return saved
    if not sys.stdin.isatty():
        print(
            json.dumps(
                {
                    **status(),
                    "error": "language_required",
                    "hint": "Use languages.py set or --lang for this run.",
                }
            ),
            file=sys.stderr,
        )
        raise SystemExit(3)
    return choose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("status", "template", "reset", "choose"):
        commands.add_parser(name)
    commands.add_parser("set").add_argument("codes", nargs="+")
    commands.add_parser("install", help="read translated JSON from stdin").add_argument("code")
    args = parser.parse_args()
    try:
        if args.action == "template":
            print(json.dumps(template(), ensure_ascii=False, indent=2))
            return
        if args.action == "install":
            install(args.code, json.load(sys.stdin))
        elif args.action == "set":
            save(args.codes)
        elif args.action == "reset":
            (config_dir() / "languages.json").unlink(missing_ok=True)
        elif args.action == "choose":
            choose()
        print(json.dumps(status(), ensure_ascii=False))
    except (ValueError, OSError) as exc:
        parser.exit(2, f"Language setup failed: {exc}\n")


if __name__ == "__main__":
    main()
