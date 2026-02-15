from flask import Flask, render_template, request, redirect, session, g, jsonify, flash
import sqlite3
import requests
import threading
import time
import datetime

app = Flask(__name__)
app.secret_key = "enterprise_secret"

DATABASE = "database.db"

BOT_TOKEN = "8051560882:AAHuNlU17uEnlS6zdqRNbt68HZKe1VV2Sj0"


# ---------------- DATABASE ----------------

def get_db():

    if "db" not in g:

        g.db = sqlite3.connect(DATABASE, check_same_thread=False)
        g.db.row_factory = sqlite3.Row

    return g.db


def init_db():

    db = get_db()

    db.execute("""
    CREATE TABLE IF NOT EXISTS users(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE,
        password TEXT,
        role TEXT,
        telegram_username TEXT UNIQUE,
        telegram_chat_id TEXT
    )
    """)

    # ✅ تم إضافة admin_id
    db.execute("""
    CREATE TABLE IF NOT EXISTS tasks(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT,
        deadline TEXT,
        status TEXT,
        user_id INTEGER,
        admin_id INTEGER
    )
    """)

    db.execute("""
    CREATE TABLE IF NOT EXISTS task_reminders(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        task_id INTEGER,
        interval_minutes INTEGER,
        last_sent TEXT
    )
    """)

    db.execute("""
    CREATE TABLE IF NOT EXISTS notifications(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        message TEXT,
        created_at TEXT
    )
    """)

    admins = [
        ("eng amr", "654321"),
        ("eng ayman", "654321")
    ]

    for u, p in admins:

        if not db.execute(
            "SELECT id FROM users WHERE username=?",
            (u,)
        ).fetchone():

            db.execute(
                "INSERT INTO users(username,password,role) VALUES(?,?,?)",
                (u, p, "admin")
            )

    db.commit()


@app.teardown_appcontext
def close_db(e=None):

    db = g.pop("db", None)

    if db:
        db.close()


# ---------------- TELEGRAM ----------------

def send_telegram(chat_id, message):

    try:

        requests.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
            data={
                "chat_id": chat_id,
                "text": message
            },
            timeout=5
        )

    except Exception as e:

        print("telegram error:", e)


def sync_telegram():

    try:

        r = requests.get(
            f"https://api.telegram.org/bot{BOT_TOKEN}/getUpdates",
            timeout=5
        ).json()

        db = sqlite3.connect(DATABASE)

        for result in r.get("result", []):

            if "message" not in result:
                continue

            chat = result["message"]["chat"]

            username = chat.get("username")
            chat_id = chat.get("id")

            if username and chat_id:

                db.execute("""
                UPDATE users
                SET telegram_chat_id=?
                WHERE telegram_username=?
                """, (str(chat_id), "@" + username))

        db.commit()
        db.close()

    except Exception as e:

        print("sync error:", e)


# ---------------- REMINDER ENGINE ----------------

def reminder_engine():

    while True:

        try:

            db = sqlite3.connect(DATABASE)
            db.row_factory = sqlite3.Row

            reminders = db.execute("""
            SELECT tr.id,tr.interval_minutes,tr.last_sent,
                   t.id as task_id,t.title,t.status,
                   u.telegram_chat_id
            FROM task_reminders tr
            JOIN tasks t ON t.id=tr.task_id
            JOIN users u ON u.id=t.user_id
            """).fetchall()

            now = datetime.datetime.now()

            for r in reminders:

                if r["status"] != "pending":
                    continue

                send = False

                if r["last_sent"] is None:

                    send = True

                else:

                    last = datetime.datetime.fromisoformat(
                        r["last_sent"]
                    )

                    diff = (now - last).total_seconds() / 60

                    if diff >= r["interval_minutes"]:
                        send = True


                if send and r["telegram_chat_id"]:

                    send_telegram(
                        r["telegram_chat_id"],
                        f"⏰ Reminder\n\nTask: {r['title']}"
                    )

                    db.execute("""
                    UPDATE task_reminders
                    SET last_sent=?
                    WHERE id=?
                    """, (
                        now.isoformat(),
                        r["id"]
                    ))


            db.commit()
            db.close()

        except Exception as e:

            print("reminder error:", e)

        time.sleep(30)


# ---------------- SYNC LOOP ----------------

def sync_loop():

    while True:

        sync_telegram()
        time.sleep(10)


threading.Thread(target=reminder_engine, daemon=True).start()
threading.Thread(target=sync_loop, daemon=True).start()


# ---------------- LOGIN ----------------

@app.route("/", methods=["GET", "POST"])
def login():

    init_db()

    if request.method == "POST":

        db = get_db()

        user = db.execute("""
        SELECT * FROM users
        WHERE username=? AND password=?
        """, (
            request.form["username"],
            request.form["password"]
        )).fetchone()

        if user:

            session["user_id"] = user["id"]
            session["role"] = user["role"]

            return redirect("/dashboard")

        flash("Wrong login")

    return render_template("login.html")


# ---------------- DASHBOARD ----------------

@app.route("/dashboard")
def dashboard():

    if "user_id" not in session:
        return redirect("/")

    db = get_db()

    if session["role"] == "admin":

        tasks = db.execute("""
        SELECT tasks.*,users.username
        FROM tasks
        JOIN users ON users.id=tasks.user_id
        ORDER BY tasks.id DESC
        """).fetchall()

        users = db.execute("""
        SELECT * FROM users
        WHERE role='user'
        ORDER BY id DESC
        """).fetchall()

        stats = {

            "users": db.execute(
                "SELECT COUNT(*) FROM users WHERE role='user'"
            ).fetchone()[0],

            "tasks": db.execute(
                "SELECT COUNT(*) FROM tasks"
            ).fetchone()[0],

            "pending": db.execute(
                "SELECT COUNT(*) FROM tasks WHERE status='pending'"
            ).fetchone()[0],

            "waiting": db.execute(
                "SELECT COUNT(*) FROM tasks WHERE status='waiting'"
            ).fetchone()[0],

            "approved": db.execute(
                "SELECT COUNT(*) FROM tasks WHERE status='approved'"
            ).fetchone()[0]

        }

        return render_template(
            "admin_dashboard.html",
            tasks=tasks,
            users=users,
            stats=stats
        )

    else:

        tasks = db.execute("""
        SELECT * FROM tasks
        WHERE user_id=?
        ORDER BY id DESC
        """, (
            session["user_id"],
        )).fetchall()

        return render_template(
            "user_dashboard.html",
            tasks=tasks
        )


# ---------------- ADD USER ----------------

@app.route("/add_user", methods=["POST"])
def add_user():

    db = get_db()

    try:

        db.execute("""
        INSERT INTO users(username,password,role,telegram_username)
        VALUES(?,?,?,?)
        """, (
            request.form["username"],
            request.form["password"],
            "user",
            request.form["telegram"]
        ))

        db.commit()

    except Exception as e:

        print(e)
        flash("Duplicate user or telegram")

    return redirect("/dashboard")


@app.route("/delete_user/<int:id>")
def delete_user(id):

    db = get_db()

    db.execute("DELETE FROM users WHERE id=?", (id,))
    db.execute("DELETE FROM tasks WHERE user_id=?", (id,))
    db.execute("""
    DELETE FROM task_reminders
    WHERE task_id NOT IN (SELECT id FROM tasks)
    """)

    db.commit()

    return redirect("/dashboard")


# ---------------- ADD TASK ----------------

@app.route("/add_task", methods=["POST"])
def add_task():

    db = get_db()

    # ✅ حفظ admin_id
    db.execute("""
    INSERT INTO tasks(title,deadline,status,user_id,admin_id)
    VALUES(?,?,?,?,?)
    """, (
        request.form["title"],
        request.form["deadline"],
        "pending",
        request.form["user_id"],
        session["user_id"]
    ))

    task_id = db.execute(
        "SELECT last_insert_rowid()"
    ).fetchone()[0]

    interval = request.form.get("interval")

    if interval:

        db.execute("""
        INSERT INTO task_reminders(task_id,interval_minutes,last_sent)
        VALUES(?,?,?)
        """, (
            task_id,
            int(interval),
            None
        ))

    # ✅ الحصول على اسم الأدمن واليوزر
    admin = db.execute(
        "SELECT username FROM users WHERE id=?",
        (session["user_id"],)
    ).fetchone()

    assigned_user = db.execute(
        "SELECT username,telegram_chat_id FROM users WHERE id=?",
        (request.form["user_id"],)
    ).fetchone()

    if assigned_user and assigned_user["telegram_chat_id"]:

        message = (
            f"📌 New Task Assigned to you ({assigned_user['username']}) "
            f"from ({admin['username']})\n\n"
            f"Task: {request.form['title']}\n"
            f"Deadline: {request.form['deadline']}\n\n"
            f"Please complete it on time."
        )

        send_telegram(
            assigned_user["telegram_chat_id"],
            message
        )

    db.commit()

    return redirect("/dashboard")


# ---------------- COMPLETE TASK ----------------

@app.route("/complete/<int:id>")
def complete(id):

    db = get_db()

    db.execute(
        "UPDATE tasks SET status='waiting' WHERE id=?",
        (id,)
    )

    db.commit()

    return redirect("/dashboard")


# ---------------- APPROVE TASK ----------------

@app.route("/approve/<int:id>")
def approve(id):

    db = get_db()

    db.execute(
        "UPDATE tasks SET status='approved' WHERE id=?",
        (id,)
    )

    db.commit()

    return redirect("/dashboard")


# ---------------- DELETE TASK ----------------

@app.route("/delete_task/<int:id>")
def delete_task(id):

    db = get_db()

    db.execute("DELETE FROM tasks WHERE id=?", (id,))
    db.execute("DELETE FROM task_reminders WHERE task_id=?", (id,))

    db.commit()

    return redirect("/dashboard")


# ---------------- LIVE NOTIFICATIONS API ----------------

@app.route("/api/notifications")
def api_notifications():

    db = get_db()

    rows = db.execute("""
    SELECT * FROM notifications
    ORDER BY id DESC
    LIMIT 20
    """).fetchall()

    return jsonify([dict(r) for r in rows])


# ---------------- LOGOUT ----------------

@app.route("/logout")
def logout():

    session.clear()

    return redirect("/")


# ---------------- RUN ----------------

if __name__ == "__main__":

    print("Server running:")
    print("http://127.0.0.1:5000")
    print("http://192.168.1.6:5000")

    app.run(host="0.0.0.0", port=5000, debug=True)
