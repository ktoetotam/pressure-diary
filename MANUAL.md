# Pressure Diary — User Manual & Use Cases

A practical, step-by-step guide to tracking home blood pressure readings and preparing doctor-ready PDF reports with an AI agent—no coding required.

---

## What You Can Do (Use Cases)

<a href="examples/collage-inputs.png"><img alt="Four effortless ways to log health data: monitor photo, handwritten notebook, medication sheet, and lab/ECG report" src="examples/collage-inputs.png" width="780"></a>

*See full-size [input examples collage](examples/collage-inputs.png) and individual files: [monitor photo](examples/demo-monitor-photo.png), [handwritten notebook](examples/demo-handwritten-diary.png), [medication plan](examples/demo-medication-plan.png), [lab/ECG report](examples/demo-lab-report.png).*

### 1. Snap a photo of your blood pressure monitor
Instead of typing numbers into a spreadsheet, take a photo of the monitor screen and send it to your agent:

> *"Log this reading in `~/private/bp/diary.csv` for today."*

<img alt="Fictional blood pressure monitor photo showing 136/90 pulse 76" src="examples/demo-monitor-photo.png" width="380">

The **bp-log** skill reads systolic, diastolic, pulse, and time directly from the display, checks for typos or swapped numbers (`systolic <= diastolic`), flags accidental duplicates, and appends a clean row to your local CSV.

---

### 2. Digitize a handwritten paper notebook in one shot
Already have pages of handwritten measurements on paper? Take a clear photo of the page and ask your agent:

> *"Transcribe this handwritten page into `~/private/bp/diary.csv` and then build a PDF summary."*

<img alt="Fictional handwritten blood pressure notebook page" src="examples/demo-handwritten-diary.png" width="380">

The agent reads every row, asks you to confirm any unclear handwriting or missing dates, and imports the entire batch via `diary.py` (which accepts a JSON array on stdin and reports exact progress if any row has an issue).

---

### 3. Generate one unified doctor-ready PDF (in any language)
Before an appointment, ask your agent:

> *"Use bp-report on my diary folder and include my medication plan."*

On first use, the agent asks:
1. **Where to store your data** — **Google Drive (recommended so readings, photos, and reports are accessible from everywhere)**, another remote folder, or a local folder.
2. **Which report language(s) you want** — English, Russian, Bulgarian, German, Arabic, and Japanese are built in; any other language is translated locally from the static labels alone.

You get **one unified A4 PDF per language (`report-<lang>.pdf`)** containing:
- **Page 1 — Visit summary:** Four KPIs (with Grade 2/3 counts), a "What to say in one minute" doctor summary, color-coded hypertension grade bands, full-span daily average & peak charts with medication-change markers, a dedicated pulse chart, and an emergency warning strip.
- **Page 2 — Recent days, About me & medication plan:** One combined chart for the latest 3–4 days with day separators, a per-day summary strip, symptom/rest tags and a matching pulse chart, plus profile badges and your medication schedule (`--meds`).
- **Page 3 — For the next appointment:** Numbered "Points to raise" with `Ask:` questions, done/open checks, practical day-to-day reminders, and red-flag emergency symptoms.
- **Page 4 — Diagnostics & evidence:** Visual blood/lab reference-range bars, urine analyses, and ECG summaries with links to archived source files (`--labs`).
- **Page 5+ — Measurements appendix:** Complete paginated table of every logged reading with grade colors, optional conditions/notes column, and medication-milestone dividers.

<a href="examples/collage-report.png"><img alt="Five-page preview of the synthetic doctor-ready A4 PDF report" src="examples/collage-report.png" width="780"></a>

*See full-size [5-page PDF report preview](examples/collage-report.png), generated from [synthetic.csv](examples/synthetic.csv), [synthetic-medications.json](examples/synthetic-medications.json), and [synthetic-labs.json](examples/synthetic-labs.json).*

---

### 4. Track blood tests, urine analyses, ECGs, medication plans, and full linked evidence
Each person's folder keeps every piece of original evidence archived and linked so you can always verify *what was checked, when, and what was actually said or sent*:
- `diary.csv` — clean numeric readings
- `medications.json` or `medications.md` — medication plan & change dates (embedded in the PDF via `--meds`)
- `labs.json` — blood tests, urine tests, ECG results, and open/done doctor checks, each linked to its source file (embedded in the PDF via `--labs`)
- `evidence/photos/` — every uploaded monitor, handwritten page, and medication photo
- `evidence/labs/` — every uploaded blood test, urine analysis, ECG, or doctor letter PDF/photo
- `evidence/messages.jsonl` — exact timestamped chat messages, symptom captions, and linked filenames

<img alt="Fictional sample medication schedule sheet" src="examples/demo-medication-plan.png" width="380">
<img alt="Fictional sample lab report with blood, urine, and ECG results" src="examples/demo-lab-report.png" width="380">

See the matching synthetic examples in [examples/synthetic-medications.json](examples/synthetic-medications.json) and [examples/synthetic-labs.json](examples/synthetic-labs.json).

---

## Step-by-Step Setup

### Step 1: Install prerequisites
You need:
- **Python 3.11+** (built in on most modern systems, or via [python.org](https://www.python.org/))
- **[uv](https://docs.astral.sh/uv/)** (recommended—automatically installs the PDF libraries in an isolated cache)
- **Fonts:** Arial (already on macOS/Windows) or DejaVu Sans (`sudo apt install fonts-dejavu-core` on Debian/Ubuntu)

### Step 2: Install the plugin in your AI harness
Keep both skill folders (`bp-log` and `bp-report`) together.

| Harness | Command (from the repository root) |
| --- | --- |
| **Claude Code** | `claude --plugin-dir ./plugin` (or inside Claude Code: `/plugin marketplace add .` then `/plugin install pressure-diary@pressure-diary-tools`) |
| **Codex** | `codex plugin marketplace add .` then `codex plugin add pressure-diary@pressure-diary-tools` |
| **Gemini CLI** | `gemini extensions install ./plugin` |
| **OpenClaw** | `openclaw plugins install ./plugin` |
| **Other Agent Skills hosts** | Copy both folders from `plugin/skills/` into your host's skills directory |

Start a **new chat session** after installing so the harness loads both skills.

### Step 3: Test with the fictional demo data
Before using real health data, try the included fictional week ([examples/synthetic.csv](examples/synthetic.csv)):

> *"Use bp-report on `examples/synthetic.csv`, mark it as demo data, and save PDFs in a new local folder."*

Or run directly from the terminal:

```sh
uv run --script plugin/skills/bp-report/scripts/report.py examples/synthetic.csv \
  --meds examples/synthetic-medications.json \
  --labs examples/synthetic-labs.json \
  --demo --out output/demo
```

### Step 4: Start your real private diary
1. Create a private folder **outside** this repository (for example `~/Documents/bp-private/`).
2. Keep **one CSV per person** so two people's readings are never mixed.
3. Send a monitor photo, handwritten page photo, or typed reading to your agent and specify that CSV path.

---

## Everyday Prompts You Can Copy

- **Log a typed reading:** *"Log 128/82, pulse 71, left arm, today at 08:15 in `~/Documents/bp-private/diary.csv`."*
- **Log from a photo:** *(attach monitor or notebook photo)* *"Log these readings in `~/Documents/bp-private/diary.csv`."*
- **Build a doctor report:** *"Generate a doctor summary and full diary PDF from `~/Documents/bp-private/diary.csv` into a new folder."*
- **Change report languages:** *"Change my saved report languages to English and Spanish."*
- **One-off language:** *"Make a one-time report in French without changing my default languages."*
- **Reset saved language preference:** *"Reset my Pressure Diary language settings."*

---

## Privacy & Safety Checklist
- **Keep real files outside git:** Never save real CSVs, photos, or PDFs inside a git repository.
- **One person per file:** The scripts cannot tell if two people's readings are mixed in one CSV.
- **No cloud uploads by the scripts:** All Python scripts run 100% locally with zero network calls. Remember that your AI chat host/model provider still processes whatever photos or text you paste into chat—if you want readings to stay completely off cloud models, use the local CLI commands in [README.md](README.md).
- **Review before sharing:** Even without names, dates and exact numbers can identify someone. Always inspect generated PDFs before emailing or printing them.
- **Not medical advice:** These tools organize and visualize numbers; they do not diagnose conditions or recommend treatment changes.
