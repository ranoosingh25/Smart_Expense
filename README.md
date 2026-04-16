# Smart Expense Tracker

A full-stack personal finance tracker with Flask backend and modern UI features:

- Home page with launch CTA
- Login / registration / forgot password / reset
- Dashboard with monthly overview (balance, income, expenses)
- Recent transactions and quick insights
- Add expense/income entries and categorize them
- History table and analytics charts (Chart.js)
- Monthly budget alert based on monthly limit
- Balance alert if monthly balance goes negative
- Monthly category report: View expenses distinguished by month and category
- Profile updates with avatar upload
- Theme toggle (light/dark)
- Report download and email send with PDF attachments
- Monthly category report: View expenses distinguished by month and category in a detailed table
- Automatic weekly and monthly reports with PDF attachments sent to registered emails
- SQLite storage (`data/smart_expense.db`)

## Setup

1. Create virtual env and install dependencies:

```powershell
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

2. Set environment variables for email (optional, but required for real email sending):

```powershell
$env:SMTP_HOST="smtp.gmail.com"
$env:SMTP_PORT="587"
$env:SMTP_USER="your_email@gmail.com"
$env:SMTP_PASSWORD="your_app_password"
```

For Gmail, use an app password instead of your regular password.

3. Run app:

```powershell
python app.py
```

4. Open: http://127.0.0.1:5000

## Notes

- Email sending uses SMTP with attachment support for PDFs.
- Set these environment variables for real email delivery:
  - `SMTP_HOST` (e.g. smtp.gmail.com)
  - `SMTP_PORT` (e.g. 587 for TLS, 465 for SSL)
  - `SMTP_USER` (username/email)
  - `SMTP_PASSWORD` (app password or SMTP password)
  - `SMTP_FROM` (optional; defaults to `SMTP_USER`)
  - `SMTP_USE_TLS` (default `true`)
  - `SMTP_USE_SSL` (default `false`)
- If SMTP isn't set, messages still print to console as fallback.
- Auto weekly (last 7 days) and monthly reports with PDF attachments are sent in a daemon thread at startup.
- File-based profile images save to `static/uploads`.
- Data persists in SQLite via `data/smart_expense.db`.
- Totals, balance, and analytics are now monthly-based.

## Project structure

- `app.py` - Flask app and route logic
- `templates/` - Jinja2 HTML views
- `static/css/style.css` - app styles
- `data/` - DB storage created at runtime

Enjoy your advanced smart expense tracker-ready prototype!
