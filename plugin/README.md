# Pressure Diary

Use **bp-log** to save readings from a message or monitor photo in a separate local CSV for each person. Use **bp-report** to create a one-page visit summary and a printable diary in your chosen languages.

On first use the agent asks for your report languages. Name any language or combination. English, Russian, Bulgarian, German, Arabic and Japanese are bundled. The agent can [translate the static labels](skills/bp-log/references/translate.md) into another language without opening a diary. Check custom translations before sharing.

Selections persist in `~/.config/pressure-diary/`. Use a separate absolute `PRESSURE_DIARY_CONFIG_DIR` per user on shared hosts. Ask the agent to change or reset the choice at any time.

Keep both skill folders together. Logging uses Python 3.11 or newer. Reporting needs the packages pinned in the script and Arial, DejaVu Sans or Liberation Sans. Additional scripts need a suitable local font. The report script declares its Python dependencies for uv. Install them before using private records.

The scripts make no network requests. Your agent may process prompts and files remotely. Choose private storage outside this plugin and review the destination before sending any report. Dates and measurements may identify someone even without a name. The plugin summarizes data and offers no medical advice.

Released under the [MIT license](LICENSE).
