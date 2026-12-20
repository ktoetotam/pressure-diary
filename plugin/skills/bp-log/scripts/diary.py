"""One private CSV per person. No global patient selection or network service."""

from __future__ import annotations

import argparse
import csv
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path

FIELDS = ("date", "time", "systolic", "diastolic", "pulse", "arm")
OPTIONAL_IMPORT = {"rested", "on_tablets", "symptoms", "notes"}


@dataclass(frozen=True)
class Reading:
    day: date
    time: str
    sys: int
    dia: int
    pulse: int | None
    arm: str

    def row(self):
        return (
            self.day.isoformat(),
            self.time,
            self.sys,
            self.dia,
            self.pulse,
            self.arm,
        )


def parse(row):
    def number(key):
        value = row[key].strip()
        if not re.fullmatch(r"[1-9][0-9]{0,2}", value):
            raise ValueError(f"{key} must be a positive integer of up to three digits")
        return int(value)

    raw = row["date"].strip()
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", raw):
        raise ValueError("use YYYY-MM-DD for date")
    try:
        day = date.fromisoformat(raw)
    except ValueError:
        raise ValueError("invalid calendar date") from None
    clock = row.get("time", "").strip()
    if clock and not re.fullmatch(r"([01][0-9]|2[0-3]):[0-5][0-9]", clock):
        raise ValueError("use HH:MM for time or leave blank")
    arm = row.get("arm", "").strip().lower() or "unknown"
    if arm not in {"left", "right", "unknown"}:
        raise ValueError("arm must be left, right or unknown")
    pulse = None if row.get("pulse", "").strip() in {"", "-", "—"} else number("pulse")
    return Reading(day, clock, number("systolic"), number("diastolic"), pulse, arm)


def read(path: Path, *, writable=False):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        fields = reader.fieldnames or []
        required = {"date", "systolic", "diastolic"}
        if (
            len(fields) != len(set(fields))
            or not required.issubset(fields)
            or set(fields) - set(FIELDS) - OPTIONAL_IMPORT
        ):
            raise ValueError("unsupported columns. Use the single-person CSV schema")
        if writable and tuple(fields) != FIELDS:
            raise ValueError("append requires the exact six-column diary header")
        rows = []
        for raw in reader:
            if None in raw or None in raw.values():
                raise ValueError(f"CSV line {reader.line_num} has the wrong column count")
            try:
                rows.append(parse(raw))
            except ValueError as exc:
                raise ValueError(f"CSV line {reader.line_num}: {exc}") from None
    return rows


def append(path: Path, record: Reading, *, repeat=False):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = path.with_name(path.name + ".lock")
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise ValueError("diary locked. Check whether another writer is active") from None
    os.close(fd)
    tmp = None
    try:
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError("choose a regular diary file")
        rows = read(path, writable=True) if path.exists() else []
        if not repeat and record in rows:
            raise ValueError("identical entry already present. Confirm a repeat before --repeat")
        with tempfile.NamedTemporaryFile(
            mode="w", dir=path.parent, encoding="utf-8", newline="", delete=False
        ) as out:
            tmp = Path(out.name)
            writer = csv.writer(out, lineterminator="\n")
            writer.writerow(FIELDS)
            writer.writerows(r.row() for r in rows)
            writer.writerow(record.row())
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
        return len(rows) + 1
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
        lock.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--repeat", action="store_true", help="allow an identical measurement")
    args = parser.parse_args()
    import json
    import sys

    try:
        fields = json.load(sys.stdin)
        if (
            not isinstance(fields, dict)
            or not {"date", "systolic", "diastolic"} <= fields.keys()
            or fields.keys() - set(FIELDS)
        ):
            raise ValueError("pass one JSON reading on stdin with date, systolic and diastolic")
        record = parse({k: str(v) if v is not None else "" for k, v in fields.items()})
        print(f"Recorded. Diary rows: {append(args.file, record, repeat=args.repeat)}")
    except (ValueError, csv.Error, OSError) as exc:
        parser.exit(2, f"Could not record reading: {exc}\n")


if __name__ == "__main__":
    main()
