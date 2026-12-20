# Pressure Diary

Use **bp-log** to save readings from a message or monitor photo in a separate local CSV for each person. Use **bp-report** to create a one-page visit summary and a printable diary in English, Russian or Bulgarian.

Keep both skill folders together. Logging uses Python 3.11 or newer. Reporting also needs ReportLab 5.1.3, pypdf 7.4.2 and Arial, DejaVu Sans or Liberation Sans. The report script declares its Python dependencies for uv. Install them before using private records.

The scripts make no network requests. Your agent may process prompts and files remotely. Choose private storage outside this plugin and review the destination before sending any report. Dates and measurements may identify someone even without a name. The plugin summarizes data and offers no medical advice.

Released under the [MIT license](LICENSE).
