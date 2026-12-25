---
name: bp-report
description: Build a single unified, doctor-ready PDF blood pressure report with color-coded hypertension grade bands, full-span daily average and peak charts, a dedicated pulse chart, recent 4-day detail, embedded medication plan, and paginated table. Use also to choose, add, change, or reset report languages.
---

## First use: storage and language setup

Check `~/.config/pressure-diary/storage.json` for the user's configured storage location (Google Drive recommended, remote folder, or local folder). If unset, ask where they want to store diaries and reports, recommending Google Drive for access from anywhere.

Before generating a report, run `python3 ../bp-log/scripts/languages.py status` relative to this skill. The helper needs only Python 3.11+. Resolve these paths against the installed skill, even if the working directory is elsewhere.

- If `languages` is empty, ask in the user's language **“Which language or languages would you like for your reports?”** Accept a free-text answer in any language. Explain that the choice is remembered on this local profile. Wait for the answer. Do not select a default based on the chat, location, or file. If they already requested particular languages, honor that request without asking twice.
- Map names to language tags, including regional or script variants when requested. Preserve order. Treat `available` as a cache, never a menu restriction. For any missing language, follow [Add a language](../bp-log/references/translate.md) yourself. Translate only the static labels, without any records.
- Save the choice with `python3 ../bp-log/scripts/languages.py set TAG [TAG ...]`. For a one-time report pass `--lang TAG [TAG ...]` to the renderer and leave the preference unchanged. Use `reset` only when asked to forget the default.
- Use the user's preferred conversational language for replies. Report languages are independent.

## Generate the unified doctor report

Use one explicitly selected single-person CSV (and optional `medications.json` or `medications.md` from that person's folder). If ownership is unclear, ask. Never merge diaries or search the machine for unrelated medical records. Choose a new private output folder outside the plugin and version control (and upload the finished PDF to the user's configured Google Drive folder if Google Drive is enabled).

Run [report.py](scripts/report.py) relative to this skill:

```sh
python3 scripts/report.py "$CSV" --meds "$MEDS" --labs "$LABS" --out "$OUT"
```

With uv, run `uv run --script scripts/report.py "$CSV" --out "$OUT"` on first use to cache dependencies, then `uv run --offline --script scripts/report.py "$CSV" --out "$OUT"` for offline runs. Optional flags:
- `--meds PATH`: embeds the person's `About me` profile badges, `What I take` medication plan, `"What to say in one minute"` doctor summary, numbered `"Points to raise"` with `Ask:` questions, `"Day to day"` reminders, vertical medication-change markers on charts, and milestone divider rows in the table.
- `--labs PATH`: adds a Diagnostics & Evidence page with visual blood/lab reference-range bars, urine/ECG results, done/open doctor checks, and links to the original archived evidence files.
- `--days N` / `--since YYYY-MM-DD`: filters the report to a recent window (such as the last 14 days or since a medication change).
- `--demo`: marks synthetic example pages only for fictional data.

The script outputs **one unified PDF per language (`report-<lang>.pdf`)** containing:
1. **Page 1 (Doctor overview):** Top-line KPIs (both systolic `≥180` and diastolic `≥110`), `"What to say in one minute"` card, per-point hypertension grade coloring for both systolic and diastolic, full-span daily average & peak charts (1 dot/day, scaling cleanly to 100+ days) with medication milestones, dedicated pulse trend chart (`100 bpm` dashed line), and emergency warning strip.
2. **Page 2 (Recent days, About me & Medication plan):** One combined reading-by-reading chart for the latest 3–4 days, separated by day lines, with a per-day summary strip (mean, peak, average pulse, count above threshold), `rested`/`headache`/`lying` condition tags under each time, and a matching pulse chart with each value labelled, plus `About me` and `What I take` cards.
3. **Page 3 (For the next appointment — when `points` or `day_to_day` provided):** Numbered `"Points to raise, most pressing first"` with `Ask:` questions, two-column `"Checks: done & still open"` + `"Day to day"` reminders, and emergency red-flag symptoms box.
4. **Page 4 (Labs, Urine & ECG — when `--labs` provided):** Visual lab reference-range bars, test dates, archived evidence link, and methodology/provenance note.
5. **Following pages:** Complete paginated measurement table with exact hypertension grade colors, full **`Conditions / Notes`** column, and bold medication-milestone divider rows.

Check the exit status, row count, and generated paths. Describe measurements clearly without diagnosing or changing treatment. Keep real health reports private and only upload to the user's authorized storage destination.
