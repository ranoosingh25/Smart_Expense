import os
import datetime
import sqlite3
from dotenv import load_dotenv
from app import send_email, generate_pdf_report, summary_for_user

# Load environment variables
load_dotenv()

def send_weekly_report_now(user_id, user_email):
    # Get last 7 days data
    now_dt = datetime.datetime.now()
    week_start = (now_dt - datetime.timedelta(days=7)).strftime('%Y-%m-%d')

    # Get summary for last 7 days
    conn = sqlite3.connect('data/smart_expense.db')
    rows = conn.execute('SELECT type, SUM(amount) as total FROM transactions WHERE user_id = ? AND date >= ? GROUP BY type', (user_id, week_start)).fetchall()
    conn.close()

    total_income = sum(r[1] or 0 for r in rows if r[0] == 'income')
    total_expense = sum(r[1] or 0 for r in rows if r[0] == 'expense')
    balance = total_income - total_expense

    body = f'Weekly Smart Expense Report (last 7 days - {week_start} to today):\nIncome: {total_income:.2f}\nExpense: {total_expense:.2f}\nBalance: {balance:.2f}\n'

    # Generate PDF
    pdf_path = generate_pdf_report(user_id, start_date=week_start)
    send_email(user_email, 'Weekly Expense Report (Manual)', body, attachment_path=str(pdf_path))

    print(f"Weekly report sent to {user_email}")

if __name__ == '__main__':
    # Get all users
    conn = sqlite3.connect('data/smart_expense.db')
    users = conn.execute('SELECT id, email FROM users').fetchall()
    conn.close()

    for user in users:
        send_weekly_report_now(user[0], user[1])