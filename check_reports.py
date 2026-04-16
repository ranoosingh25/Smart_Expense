import sqlite3
conn = sqlite3.connect('data/smart_expense.db')
c = conn.cursor()
c.execute('SELECT email, last_report_sent, last_monthly_report_sent FROM users')
print('Users and last report dates:')
for row in c.fetchall():
    print(row)
conn.close()