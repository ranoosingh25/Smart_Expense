import os
import sqlite3
import hashlib
import uuid
import datetime
import csv
import threading
import smtplib
import ssl
from email.message import EmailMessage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.base import MIMEBase
from email import encoders
from pathlib import Path
from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify, send_file
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash
from fpdf import FPDF
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "smart_expense.db"
UPLOAD_FOLDER = BASE_DIR / "static" / "uploads"
ALLOWED_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "gif"}

app = Flask(__name__)
app.secret_key = os.environ.get("SMART_EXPENSE_SECRET", "super-secret-key-1234")
app.config["UPLOAD_FOLDER"] = str(UPLOAD_FOLDER)
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # 2 MB

os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

app.jinja_env.globals.update(datetime=datetime)


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            name TEXT NOT NULL,
            avatar TEXT,
            monthly_budget REAL DEFAULT 0,
            theme TEXT DEFAULT 'light',
            last_report_sent DATE,
            last_monthly_report_sent DATE
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            date TEXT NOT NULL,
            description TEXT,
            category TEXT NOT NULL,
            amount REAL NOT NULL,
            type TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id)
        )
    """)

    conn.commit()
    conn.close()


def allowed_file(filename):
    return "." in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_IMAGE_EXTENSIONS


def generate_pdf_report(user_id, start_date=None):
    if start_date:
        query = 'SELECT type, SUM(amount) as total FROM transactions WHERE user_id = ? AND date >= ? GROUP BY type'
        params = (user_id, start_date)
        trans_query = 'SELECT * FROM transactions WHERE user_id = ? AND date >= ? ORDER BY date DESC'
        trans_params = (user_id, start_date)
    else:
        query = 'SELECT type, SUM(amount) as total FROM transactions WHERE user_id = ? GROUP BY type'
        params = (user_id,)
        trans_query = 'SELECT * FROM transactions WHERE user_id = ? ORDER BY date DESC'
        trans_params = (user_id,)
    
    conn = get_db()
    rows = conn.execute(query, params).fetchall()
    transactions = conn.execute(trans_query, trans_params).fetchall()
    conn.close()
    
    total_income = 0.0
    total_expense = 0.0
    for r in rows:
        if r['type'] == 'income':
            total_income = r['total'] or 0
        elif r['type'] == 'expense':
            total_expense = r['total'] or 0
    balance = total_income - total_expense

    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Arial", size=12)

    pdf.cell(200, 10, txt="Smart Expense Tracker Report", ln=True, align='C')
    pdf.ln(10)

    pdf.cell(200, 10, txt=f"Total Income: {total_income:.2f}", ln=True)
    pdf.cell(200, 10, txt=f"Total Expense: {total_expense:.2f}", ln=True)
    pdf.cell(200, 10, txt=f"Balance: {balance:.2f}", ln=True)
    pdf.ln(10)

    # Monthly Category Breakdown
    pdf.cell(200, 10, txt="Monthly Category Breakdown:", ln=True)
    pdf.ln(5)
    
    # Get categories and monthly data
    conn = get_db()
    categories = conn.execute('SELECT DISTINCT category FROM transactions WHERE user_id = ? AND type="expense" ORDER BY category', (user_id,)).fetchall()
    categories = [c['category'] for c in categories]
    
    monthly_rows = conn.execute('''
        SELECT strftime('%Y-%m', date) as month, category, SUM(amount) as total
        FROM transactions
        WHERE user_id = ? AND type='expense'
        GROUP BY month, category
        ORDER BY month DESC, category
    ''', (user_id,)).fetchall()
    conn.close()
    
    # Table header
    pdf.set_font("Arial", size=10)
    col_width = 200 / (len(categories) + 2)
    pdf.cell(col_width, 10, txt="Month", border=1)
    for cat in categories:
        pdf.cell(col_width, 10, txt=cat[:10], border=1)  # Truncate long names
    pdf.cell(col_width, 10, txt="Total", border=1)
    pdf.ln()
    
    # Organize data
    data = {}
    for row in monthly_rows:
        month = row['month']
        if month not in data:
            data[month] = {}
        data[month][row['category']] = row['total']
    
    months = sorted(data.keys(), reverse=True)
    
    for month in months:
        pdf.cell(col_width, 10, txt=month, border=1)
        total = 0
        for cat in categories:
            val = data[month].get(cat, 0)
            pdf.cell(col_width, 10, txt=f"{val:.2f}" if val else "-", border=1)
            total += val
        pdf.cell(col_width, 10, txt=f"{total:.2f}", border=1)
        pdf.ln()

    pdf.ln(10)
    pdf.set_font("Arial", size=12)
    pdf.cell(200, 10, txt="Transactions:", ln=True)
    pdf.ln(5)
    pdf.set_font("Arial", size=10)

    for t in transactions:
        pdf.cell(200, 10, txt=f"{t['date']} - {t['type']} - {t['category']} - {t['description']} - {t['amount']:.2f}", ln=True)

    period = 'all' if not start_date else start_date.replace('-', '')
    report_path = DATA_DIR / f"report_{user_id}_{period}.pdf"
    pdf.output(str(report_path))
    return report_path


def send_email(to_email, subject, body, attachment_path=None):
    smtp_host = os.environ.get('SMTP_HOST', '').strip()
    smtp_port = int(os.environ.get('SMTP_PORT', 587))
    smtp_user = os.environ.get('SMTP_USER', '').strip()
    smtp_password = os.environ.get('SMTP_PASSWORD', '').strip()
    smtp_from = os.environ.get('SMTP_FROM', smtp_user).strip()
    use_ssl = os.environ.get('SMTP_USE_SSL', 'false').lower() in ('true', '1', 'yes')
    use_tls = os.environ.get('SMTP_USE_TLS', 'true').lower() in ('true', '1', 'yes')

    if not smtp_host or not smtp_user or not smtp_password:
        print(f"[EMAIL - FALLBACK] To: {to_email}; Subject: {subject}; Body: {body}")
        return

    message = MIMEMultipart()
    message['From'] = smtp_from
    message['To'] = to_email
    message['Subject'] = subject

    message.attach(MIMEText(body, 'plain'))

    if attachment_path and os.path.exists(attachment_path):
        with open(attachment_path, 'rb') as f:
            part = MIMEBase('application', 'octet-stream')
            part.set_payload(f.read())
            encoders.encode_base64(part)
            part.add_header('Content-Disposition', f'attachment; filename={os.path.basename(attachment_path)}')
            message.attach(part)

    context = ssl.create_default_context()

    try:
        if use_ssl:
            server = smtplib.SMTP_SSL(smtp_host, smtp_port, context=context, timeout=15)
        else:
            server = smtplib.SMTP(smtp_host, smtp_port, timeout=15)
            if use_tls:
                server.starttls(context=context)

        server.login(smtp_user, smtp_password)
        server.send_message(message)
        server.quit()
        print(f"[EMAIL - SENT] To: {to_email}; Subject: {subject}")
    except Exception as e:
        print(f"[EMAIL - ERROR] To: {to_email}; Subject: {subject}; Error: {e}")


def get_current_user():
    user_id = session.get('user_id')
    if not user_id:
        return None
    conn = get_db()
    user = conn.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()
    conn.close()
    return user


def summary_for_user(user_id, monthly=False):
    now = datetime.datetime.now()
    if monthly:
        start = now.replace(day=1).strftime('%Y-%m-%d')
        query = 'SELECT type, SUM(amount) as total FROM transactions WHERE user_id = ? AND date >= ? GROUP BY type'
        params = (user_id, start)
    else:
        query = 'SELECT type, SUM(amount) as total FROM transactions WHERE user_id = ? GROUP BY type'
        params = (user_id,)
    conn = get_db()
    rows = conn.execute(query, params).fetchall()
    conn.close()
    total_income = 0.0
    total_expense = 0.0
    for r in rows:
        if r['type'] == 'income':
            total_income = r['total'] or 0
        elif r['type'] == 'expense':
            total_expense = r['total'] or 0
    return {
        'income': float(total_income),
        'expense': float(total_expense),
        'balance': float(total_income - total_expense)
    }


def monthly_expense_for_user(user_id):
    now = datetime.datetime.now()
    start = now.replace(day=1).strftime('%Y-%m-%d')
    conn = get_db()
    s = conn.execute(
        "SELECT SUM(amount) AS total FROM transactions WHERE user_id = ? AND type='expense' AND date >= ?",
        (user_id, start)
    ).fetchone()
    conn.close()
    return float(s['total'] or 0)


@app.route('/')
def home():
    return render_template('home.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form['email'].strip().lower()
        password = request.form['password']
        conn = get_db()
        user = conn.execute('SELECT * FROM users WHERE email = ?', (email,)).fetchone()
        conn.close()

        if user and check_password_hash(user['password'], password):
            session['user_id'] = user['id']
            flash('Login successful.', 'success')
            return redirect(url_for('dashboard'))

        flash('Invalid credentials, please try again.', 'danger')

    return render_template('login.html')


@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        name = request.form['name'].strip()
        email = request.form['email'].strip().lower()
        password = request.form['password']
        confirm = request.form['confirm']

        if password != confirm:
            flash('Passwords do not match.', 'warning')
            return render_template('register.html')

        pw_hash = generate_password_hash(password)

        conn = get_db()
        try:
            conn.execute('INSERT INTO users (name, email, password) VALUES (?, ?, ?)', (name, email, pw_hash))
            conn.commit()
            flash('Account created. Please login.', 'success')
            return redirect(url_for('login'))
        except sqlite3.IntegrityError:
            flash('Email already exists.', 'danger')
        finally:
            conn.close()

    return render_template('register.html')


@app.route('/forgot', methods=['GET', 'POST'])
def forgot_password():
    if request.method == 'POST':
        email = request.form['email'].strip().lower()
        conn = get_db()
        user = conn.execute('SELECT * FROM users WHERE email = ?', (email,)).fetchone()
        conn.close()

        if user:
            token = uuid.uuid4().hex
            reset_link = url_for('reset_password', token=token, _external=True)
            # In production, store token and ensure expiration.
            send_email(email, 'Password reset for Smart Expense Tracker', f'Click to reset: {reset_link}')
            flash('Password reset email sent (check console in this demo).', 'info')
            return redirect(url_for('login'))

        flash('Email not found.', 'danger')

    return render_template('forgot.html')


@app.route('/reset/<token>', methods=['GET', 'POST'])
def reset_password(token):
    # This demo doesn’t support real tokens. Provide direct reset via email existence.
    if request.method == 'POST':
        email = request.form['email'].strip().lower()
        password = request.form['password']
        confirm = request.form['confirm']

        if password != confirm:
            flash('Passwords do not match.', 'warning')
            return render_template('reset.html', token=token)

        pw_hash = generate_password_hash(password)
        conn = get_db()
        conn.execute('UPDATE users SET password = ? WHERE email = ?', (pw_hash, email))
        conn.commit()
        conn.close()
        flash('Password updated, please login.', 'success')
        return redirect(url_for('login'))
    return render_template('reset.html', token=token)


@app.route('/logout')
def logout():
    session.pop('user_id', None)
    flash('Logged out.', 'success')
    return redirect(url_for('login'))


@app.route('/dashboard')
def dashboard():
    user = get_current_user()
    if not user:
        return redirect(url_for('login'))

    summary = summary_for_user(user['id'], monthly=True)
    month_expense = monthly_expense_for_user(user['id'])
    recent = get_db().execute(
        'SELECT * FROM transactions WHERE user_id = ? ORDER BY date DESC LIMIT 8', (user['id'],)
    ).fetchall()
    
    # Get all transactions for history section
    all_transactions = get_db().execute(
        'SELECT * FROM transactions WHERE user_id = ? ORDER BY date DESC', (user['id'],)
    ).fetchall()

    categories = get_db().execute(
        "SELECT category, SUM(amount) as total FROM transactions WHERE user_id = ? AND type='expense' AND date >= ? GROUP BY category",
        (user['id'], datetime.datetime.now().replace(day=1).strftime('%Y-%m-%d'))
    ).fetchall()

    spend_data = [{'category': r['category'], 'total': r['total']} for r in categories]

    return render_template('dashboard.html', user=user, summary=summary, monthly=month_expense, 
                           recent=recent, all_transactions=all_transactions, spend_data=spend_data)


@app.route('/add-expense', methods=['POST'])
def add_expense():
    user = get_current_user()
    if not user:
        return jsonify({'success': False, 'message': 'Not logged in'}), 401

    trans_type = request.form['type']
    amount = float(request.form['amount'])
    category = request.form['category']
    description = request.form.get('description', '').strip()
    date = request.form.get('date') or datetime.datetime.now().strftime('%Y-%m-%d')

    conn = get_db()
    conn.execute(
        'INSERT INTO transactions (user_id, date, description, category, amount, type) VALUES (?, ?, ?, ?, ?, ?)',
        (user['id'], date, description, category, amount, trans_type)
    )
    conn.commit()

    if trans_type == 'expense' and user['monthly_budget'] > 0:
        spent = monthly_expense_for_user(user['id'])
        if spent > user['monthly_budget']:
            send_email(user['email'], 'Budget Alert', f'You have exceeded your monthly budget of {user["monthly_budget"]:.2f}. Spent: {spent:.2f}.')

    # Check monthly balance
    summary = summary_for_user(user['id'], monthly=True)
    if summary['balance'] < 0:
        send_email(user['email'], 'Balance Alert', f'Your monthly balance is negative: {summary["balance"]:.2f}. Please review your expenses.')

    conn.close()
    return redirect(url_for('dashboard'))


@app.route('/edit-transaction/<int:transaction_id>', methods=['GET', 'POST'])
def edit_transaction(transaction_id):
    user = get_current_user()
    if not user:
        return redirect(url_for('login'))

    conn = get_db()
    transaction = conn.execute('SELECT * FROM transactions WHERE id = ? AND user_id = ?', (transaction_id, user['id'])).fetchone()
    
    if not transaction:
        conn.close()
        flash('Transaction not found.', 'error')
        return redirect(url_for('dashboard'))

    if request.method == 'POST':
        trans_type = request.form['type']
        amount = float(request.form['amount'])
        category = request.form['category']
        description = request.form.get('description', '').strip()
        date = request.form['date']

        conn.execute(
            'UPDATE transactions SET date = ?, description = ?, category = ?, amount = ?, type = ? WHERE id = ? AND user_id = ?',
            (date, description, category, amount, trans_type, transaction_id, user['id'])
        )
        conn.commit()
        conn.close()
        
        flash('Transaction updated successfully.', 'success')
        return redirect(url_for('dashboard'))
    
    conn.close()
    return render_template('edit_transaction.html', transaction=transaction)


@app.route('/delete-transaction/<int:transaction_id>', methods=['POST'])
def delete_transaction(transaction_id):
    user = get_current_user()
    if not user:
        return jsonify({'success': False, 'message': 'Not logged in'}), 401

    conn = get_db()
    result = conn.execute('DELETE FROM transactions WHERE id = ? AND user_id = ?', (transaction_id, user['id']))
    conn.commit()
    conn.close()
    
    if result.rowcount > 0:
        return jsonify({'success': True, 'message': 'Transaction deleted successfully.'})
    else:
        return jsonify({'success': False, 'message': 'Transaction not found.'}), 404


@app.route('/set-budget', methods=['POST'])
def set_budget():
    user = get_current_user()
    if not user:
        return redirect(url_for('login'))

    try:
        budget = float(request.form['monthly_budget'])
    except ValueError:
        budget = 0

    conn = get_db()
    conn.execute('UPDATE users SET monthly_budget = ? WHERE id = ?', (budget, user['id']))
    conn.commit()
    conn.close()

    flash('Monthly budget updated.', 'success')
    return redirect(url_for('dashboard'))


@app.route('/update-profile', methods=['POST'])
def update_profile():
    user = get_current_user()
    if not user:
        return redirect(url_for('login'))

    name = request.form['name'].strip()
    email = request.form['email'].strip().lower()

    avatar_filename = user['avatar']
    if 'avatar' in request.files:
        file = request.files['avatar']
        if file and allowed_file(file.filename):
            filename = secure_filename(f"{user['id']}_{uuid.uuid4().hex}_{file.filename}")
            path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
            file.save(path)
            avatar_filename = filename

    conn = get_db()
    conn.execute('UPDATE users SET name = ?, email = ?, avatar = ? WHERE id = ?', (name, email, avatar_filename, user['id']))
    conn.commit()
    conn.close()

    flash('Profile updated successfully.', 'success')
    return redirect(url_for('dashboard'))


@app.route('/settings', methods=['POST'])
def update_settings():
    user = get_current_user()
    if not user:
        return redirect(url_for('login'))

    theme = request.form.get('theme', 'light')
    conn = get_db()
    conn.execute('UPDATE users SET theme = ? WHERE id = ?', (theme, user['id']))
    conn.commit()
    conn.close()

    flash('Theme setting saved.', 'info')
    return redirect(url_for('dashboard'))


@app.route('/analytics-data')
def analytics_data():
    user = get_current_user()
    if not user:
        return jsonify({'success': False}), 401

    now = datetime.datetime.now()
    start = now.replace(day=1).strftime('%Y-%m-%d')
    conn = get_db()
    rows = conn.execute('SELECT category, SUM(amount) as total FROM transactions WHERE user_id = ? AND type="expense" AND date >= ? GROUP BY category', (user['id'], start)).fetchall()
    conn.close()
    data = [{'category': r['category'], 'total': r['total']} for r in rows]
    return jsonify(data)


@app.route('/monthly-category-report')
def monthly_category_report():
    user = get_current_user()
    if not user:
        return redirect(url_for('login'))

    conn = get_db()
    # Get all categories
    categories = conn.execute('SELECT DISTINCT category FROM transactions WHERE user_id = ? AND type="expense" ORDER BY category', (user['id'],)).fetchall()
    categories = [c['category'] for c in categories]

    # Get monthly expenses by category
    rows = conn.execute('''
        SELECT strftime('%Y-%m', date) as month, category, SUM(amount) as total
        FROM transactions
        WHERE user_id = ? AND type='expense'
        GROUP BY month, category
        ORDER BY month DESC, category
    ''', (user['id'],)).fetchall()
    conn.close()

    # Organize data into a dict of month -> {category: total}
    data = {}
    for row in rows:
        month = row['month']
        if month not in data:
            data[month] = {}
        data[month][row['category']] = row['total']

    # Sort months descending
    months = sorted(data.keys(), reverse=True)

    # Precompute row totals for each month to avoid Jinja scope issues
    row_totals = {}
    for month in months:
        row_totals[month] = sum(data[month].get(cat, 0) for cat in categories)

    return render_template(
        'monthly_category_report.html',
        user=user,
        data=data,
        months=months,
        categories=categories,
        row_totals=row_totals
    )


@app.route('/download-report')
def download_report():
    user = get_current_user()
    if not user:
        return redirect(url_for('login'))

    conn = get_db()
    transactions = conn.execute('SELECT * FROM transactions WHERE user_id = ? ORDER BY date DESC', (user['id'],)).fetchall()
    conn.close()

    report_path = DATA_DIR / f"report_{user['id']}.csv"
    with open(report_path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(['Date', 'Type', 'Category', 'Description', 'Amount'])
        for t in transactions:
            writer.writerow([t['date'], t['type'], t['category'], t['description'], t['amount']])

    return send_file(str(report_path), as_attachment=True, download_name='expense_report.csv')


@app.route('/send-report')
def send_report():
    user = get_current_user()
    if not user:
        return redirect(url_for('login'))

    # Generate report text
    summary = summary_for_user(user['id'], monthly=True)
    body = 'Smart Expense Tracker Monthly Report:\n'
    body += f"Total income: {summary['income']:.2f}\nTotal expense: {summary['expense']:.2f}\nBalance: {summary['balance']:.2f}\n"
    body += 'Thank you for using Smart Expense Tracker!'

    # Generate PDF
    now = datetime.datetime.now()
    start = now.replace(day=1).strftime('%Y-%m-%d')
    pdf_path = generate_pdf_report(user['id'], start_date=start)
    send_email(user['email'], 'Your Monthly Expense Report', body, attachment_path=str(pdf_path))

    conn = get_db()
    conn.execute('UPDATE users SET last_report_sent = ? WHERE id = ?', (datetime.date.today().isoformat(), user['id']))
    conn.commit()
    conn.close()

    flash('Report sent (check console in demo).', 'success')
    return redirect(url_for('dashboard'))


def auto_send_reports():
    while True:
        conn = get_db()
        users = conn.execute('SELECT * FROM users').fetchall()
        now = datetime.date.today()

        for u in users:
            last_weekly = u['last_report_sent']
            last_monthly = u['last_monthly_report_sent']
            send_weekly = False
            send_monthly = False

            # Weekly check
            if last_weekly:
                try:
                    last_w = datetime.date.fromisoformat(last_weekly)
                except ValueError:
                    last_w = now - datetime.timedelta(days=30)
            else:
                last_w = now - datetime.timedelta(days=30)

            if (now - last_w).days >= 7:
                send_weekly = True

            # Monthly check - send on first of month if not sent this month
            if now.day == 1:
                if not last_monthly or datetime.date.fromisoformat(last_monthly).month != now.month:
                    send_monthly = True

            if send_weekly:
                summary = summary_for_user(u['id'], monthly=False)  # Weekly lifetime? or last 7 days? Let's do last 7 days for weekly
                now_dt = datetime.datetime.now()
                week_start = (now_dt - datetime.timedelta(days=7)).strftime('%Y-%m-%d')
                conn2 = get_db()
                rows = conn2.execute('SELECT type, SUM(amount) as total FROM transactions WHERE user_id = ? AND date >= ? GROUP BY type', (u['id'], week_start)).fetchall()
                conn2.close()
                total_income = sum(r['total'] or 0 for r in rows if r['type'] == 'income')
                total_expense = sum(r['total'] or 0 for r in rows if r['type'] == 'expense')
                balance = total_income - total_expense
                body = f'Automated Weekly Smart Expense Report (last 7 days):\nIncome: {total_income:.2f}\nExpense: {total_expense:.2f}\nBalance: {balance:.2f}\n'
                pdf_path = generate_pdf_report(u['id'], start_date=week_start)
                send_email(u['email'], 'Weekly Expense Report', body, attachment_path=str(pdf_path))
                conn.execute('UPDATE users SET last_report_sent = ? WHERE id = ?', (now.isoformat(), u['id']))
                conn.commit()

            if send_monthly:
                now_dt = datetime.datetime.now()
                month_start = now_dt.replace(day=1).strftime('%Y-%m-%d')
                conn2 = get_db()
                rows = conn2.execute('SELECT type, SUM(amount) as total FROM transactions WHERE user_id = ? AND date >= ? GROUP BY type', (u['id'], month_start)).fetchall()
                conn2.close()
                total_income = sum(r['total'] or 0 for r in rows if r['type'] == 'income')
                total_expense = sum(r['total'] or 0 for r in rows if r['type'] == 'expense')
                balance = total_income - total_expense
                body = f'Automated Monthly Smart Expense Report:\nIncome: {total_income:.2f}\nExpense: {total_expense:.2f}\nBalance: {balance:.2f}\n'
                pdf_path = generate_pdf_report(u['id'], start_date=month_start)
                send_email(u['email'], 'Monthly Expense Report', body, attachment_path=str(pdf_path))
                conn.execute('UPDATE users SET last_monthly_report_sent = ? WHERE id = ?', (now.isoformat(), u['id']))
                conn.commit()

        conn.close()
        # Sleep 24 hours
        import time
        time.sleep(86400)


if __name__ == '__main__':
    init_db()
    # start periodic report thread
    t = threading.Thread(target=auto_send_reports, daemon=True)
    t.start()
    app.run(debug=True)
