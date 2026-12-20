# Pressure Diary

Turn a home blood pressure diary into a one-page visit summary and a printable record. Two agent skills handle logging and reporting. You can also use the Python scripts directly. Choose any report language by name. The agent can prepare several translations in one run.

<table>
<tr><td width="46%"><img alt="Fictional one-page visit summary with daily means and peaks" src="examples/summary.png"></td><td>

**bp-log** saves a reading from text or an agent-readable monitor photo. It checks dates, times and numbers and flags exact duplicates.

**bp-report** generates two A4 documents per language.

- The summary has four figures and two daily charts.
- The full diary opens with [five full-width daily charts](examples/diary.png), followed by the summary, older charts and every reading in a paginated table.

The [fictional week](examples/synthetic.csv) contains 130 readings. It includes quick left/right rechecks, long gaps, an evening spike, missing pulse values and a partial final day. No account, messaging bot or browser is needed to run the scripts.

</td></tr>
</table>

## Choose your languages

On first use either skill asks **“Which language or languages would you like for your reports?”** Answer in your own words, for example “English and European Portuguese.” You can ask the agent to change this choice later, reset it or make a single report in another language.

English, Russian, Bulgarian, German, Arabic and Japanese labels are included. For any other language the agent translates the fixed [label template](plugin/skills/bp-log/locales/en.json) once and saves it locally. A translation needs only labels. The diary and photos are never required for this step. Ask a fluent reader to review unfamiliar clinical wording before relying on a new translation.

The renderer supports Unicode text, right-to-left labels and local font fallback. A font covering the requested script must be installed. If needed, set `PRESSURE_DIARY_FONT` to an absolute local font path. The chart layout, 24-hour times, day.month.year dates and numeric values stay consistent across languages.

### Command-line preferences

With no `--lang` argument, the first interactive report prompts and remembers your selection. An unattended run with no preference exits with code 3 and a JSON question before reading the CSV. The raw JSON logging script stays noninteractive so it can accept measurements over stdin.

```sh
prefs=plugin/skills/bp-log/scripts/languages.py
python3 "$prefs" status
python3 "$prefs" set en de
python3 "$prefs" reset
```

The Python scripts do not call a translation service. For an additional language, ask your agent or run `python3 "$prefs" template > labels.json`, translate the JSON values, then run `python3 "$prefs" install pt-BR < labels.json` and `python3 "$prefs" set pt-BR` for Brazilian Portuguese. See [translation instructions](plugin/skills/bp-log/references/translate.md). Use `--lang en` for an English-only run without changing preferences.

Preferences and custom label files are stored under `~/.config/pressure-diary/`. Set `PRESSURE_DIARY_CONFIG_DIR` to a separate absolute directory per user on a shared host. Resetting the language choice keeps locally created labels available. The settings file contains only language tags.

## Try it with fictional data

From the repository root, use Python 3.11+ and [uv](https://docs.astral.sh/uv/). The first run may download Python packages. Linux hosts need DejaVu Sans regular and bold, for example the Debian package `fonts-dejavu-core`. The renderer also looks for Arial on macOS and Windows and Liberation Sans on Debian-based hosts.

```sh
uv run --script plugin/skills/bp-report/scripts/report.py examples/synthetic.csv --demo --out output/demo
```

For English, choose `en` and open `output/demo/summary-en.pdf` and `output/demo/diary-en.pdf`. Choose a fresh output directory for each run. After setup, add `--offline` immediately after `uv run` to use cached packages.

Alternatively, install the pinned packages in an isolated Python environment.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python plugin/skills/bp-report/scripts/report.py examples/synthetic.csv --demo --out output/first
```

On Windows use `.venv\Scripts\python.exe` for the virtual environment commands.

## Install the two skills

Choose one method. Keep the two skill folders together. The reporter imports the diary parser. Give your agent the path to the Python environment above or make uv available to it. Review local plugins before installing. Only the two skills and their scripts are needed at runtime.

| Host | Install from the extracted repository root |
| --- | --- |
| [Codex](https://developers.openai.com/plugins/build/plugins) | Run `codex plugin marketplace add .` followed by `codex plugin add pressure-diary@pressure-diary-tools`. |
| [Claude Code](https://code.claude.com/docs/en/plugins) | Launch `claude --plugin-dir ./plugin`. For persistent installation, run `/plugin marketplace add .` and `/plugin install pressure-diary@pressure-diary-tools` in Claude Code. |
| [OpenClaw](https://docs.openclaw.ai/plugins/bundles) | Run `openclaw plugins install ./plugin`. Review the local source and requested skills before confirming. Some versions request `--force` for a local path and `--accept-capabilities` for the skills. Check `openclaw skills list` for both skills. |
| [Gemini CLI](https://geminicli.com/docs/extensions/reference/) | Run `gemini extensions install ./plugin` and start a new session. |
| [GitHub Copilot](https://docs.github.com/en/copilot/how-tos/copilot-on-github/customize-copilot/customize-cloud-agent/add-skills) | Copy the two folders under `plugin/skills/` into the project's `.github/skills/` directory. |
| Other Agent Skills hosts | Copy both folders into the host's supported skills directory. The host needs permission to run local Python scripts. |

Start a fresh session. Try asking the agent to “Use bp-report on examples/synthetic.csv, mark it as demo data and make PDFs in a new local folder.” If you installed just the plugin, give the agent the full path to the example in the extracted repository.

## Record measurements

Use a separate private folder for each person. To try the logging script with a fictional reading in a disposable directory on macOS or Linux, run

```sh
demo_dir=$(mktemp -d)
printf '%s\n' '{"date":"2001-04-01","time":"10:18","systolic":136,"diastolic":90,"pulse":76,"arm":"unknown"}' |
  python3 plugin/skills/bp-log/scripts/diary.py "$demo_dir/diary.csv"
uv run --offline --script plugin/skills/bp-report/scripts/report.py "$demo_dir/diary.csv" --demo --out "$demo_dir/reports"
```

For real data, send one JSON object over standard input, keep the diary outside the repo, omit `--demo` and choose a private output directory. Avoid placing private values in shell history. A duplicate is rejected unless you explicitly add `--repeat`. If a write is interrupted, check the CSV and confirm no writer is running before removing a stale adjacent `.lock` file.

### CSV format

```csv
date,time,systolic,diastolic,pulse,arm
2001-04-01,10:18,136,90,76,unknown
```

The logger writes exactly these six columns. The reporter requires only `date` (YYYY-MM-DD), `systolic` and `diastolic` (integer mmHg). Time uses local 24-hour HH:MM. Pulse is an integer in beats per minute. Arm accepts `left`, `right` or `unknown`. Optional values may be blank. For compatible existing diaries, the reporter ignores the optional columns `rested`, `on_tablets`, `symptoms` and `notes`. Other columns are rejected. The logger refuses to overwrite an extended CSV.

### Reading the report

- Each measurement has equal weight. Averages round to the nearest whole number with halves rounded up. Missing pulses are excluded.
- The daily peak is the highest systolic value paired with the diastolic value from that measurement. The first matching CSV row wins a tie.
- The four figures cover the complete input. The last figure counts readings above the [American Heart Association severe range thresholds](https://www.heart.org/en/health-topics/high-blood-pressure/understanding-blood-pressure-readings) for adults. A systolic value above 180 or a diastolic value above 120 mmHg counts once per reading, even if both qualify. These highlights do not establish an emergency. This display is intended for nonpregnant adults.
- Red diamonds mark individual values over those limits on the daily detail and peak charts. Pink shading marks the systolic range above 180 only. The count includes all qualifying readings, even when a different reading represents that day's peak.
- Each daily header shows the date, average pressure, highest systolic pair and its time, average pulse and count above threshold. Individual pulse values remain in the tables.
- The summary charts cover up to ten most recent recorded days. Earlier daily charts appear in the appendix. The individual day plots follow file order at equal spacing. A dash indicates missing data.
- The scripts verify the one-page length and extract every table row from the finished PDF before releasing the files.

## Privacy and scope

The example is synthetic. **Reports you generate from real measurements contain sensitive information.** Dates, times and values can identify someone even when names are absent. Review every file before sharing. Only use a single person's data per input. The scripts cannot recognize mixed records from numbers alone.

The scripts make no network calls. Your agent host, model provider, shell history, chat logs and backups may retain inputs. Use the local CLI if you do not want readings to pass through an agent. No Telegram integration, cloud upload, patient profile or medication history is bundled. The tools summarize records and offer no diagnosis or treatment advice.

## Development

Run `uv run --with-requirements requirements.txt python -B -m unittest discover -s tests -v` from the repository root. Tests use fictional records, including a multi-page diary, and check that free-text notes and file paths stay out of reports.

The [MIT license](LICENSE) attributes the project to Pressure Diary contributors. Share reviewed source archives. Publishing from a personal account or making new commits under a personal Git identity can reveal who you are.
