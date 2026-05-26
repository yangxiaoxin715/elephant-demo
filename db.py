import sqlite3
import json
from datetime import date

DB_PATH = "elephant.db"

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL DEFAULT '',
            text_id INTEGER NOT NULL,
            date TEXT NOT NULL,
            recall_text TEXT,
            score REAL,
            feedback TEXT,
            errors TEXT,
            missing TEXT,
            correct TEXT,
            time_spent INTEGER,
            created_at TEXT DEFAULT (datetime('now', 'localtime'))
        );

        CREATE TABLE IF NOT EXISTS plans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL DEFAULT '',
            date TEXT NOT NULL,
            plan_json TEXT NOT NULL,
            created_at TEXT DEFAULT (datetime('now', 'localtime')),
            UNIQUE(user_id, date)
        );

        CREATE TABLE IF NOT EXISTS config (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS review_schedule (
            user_id TEXT NOT NULL DEFAULT '',
            text_id INTEGER NOT NULL,
            next_review_date TEXT,
            review_count INTEGER DEFAULT 0,
            consecutive_good INTEGER DEFAULT 0,
            mastered INTEGER DEFAULT 0,
            last_score REAL,
            PRIMARY KEY (user_id, text_id)
        );
    """)
    # 兼容旧数据库：补充缺失的列
    for table, col, definition in [
        ("sessions", "feedback", "TEXT"),
        ("sessions", "user_id", "TEXT NOT NULL DEFAULT ''"),
        ("plans", "user_id", "TEXT NOT NULL DEFAULT ''"),
        ("review_schedule", "user_id", "TEXT NOT NULL DEFAULT ''"),
    ]:
        try:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {definition}")
            conn.commit()
        except Exception:
            pass  # 列已存在，忽略

    conn.commit()
    conn.close()

def save_session(user_id, text_id, recall_text, score, feedback, errors, missing, correct, time_spent):
    conn = get_db()
    cursor = conn.execute(
        """INSERT INTO sessions (user_id, text_id, date, recall_text, score, feedback, errors, missing, correct, time_spent)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            user_id,
            text_id,
            date.today().isoformat(),
            recall_text,
            score,
            feedback,
            json.dumps(errors, ensure_ascii=False),
            json.dumps(missing, ensure_ascii=False),
            json.dumps(correct, ensure_ascii=False),
            time_spent,
        )
    )
    session_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return session_id

def get_session(session_id):
    conn = get_db()
    row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
    conn.close()
    if row:
        d = dict(row)
        d['errors'] = json.loads(d['errors'] or '[]')
        d['missing'] = json.loads(d['missing'] or '[]')
        d['correct'] = json.loads(d['correct'] or '[]')
        return d
    return None

def get_recent_sessions(days=7):
    conn = get_db()
    rows = conn.execute(
        """SELECT * FROM sessions
           WHERE date >= date('now', ?, 'localtime')
           ORDER BY created_at DESC""",
        (f"-{days} days",)
    ).fetchall()
    conn.close()
    result = []
    for row in rows:
        d = dict(row)
        d['errors'] = json.loads(d['errors'] or '[]')
        d['missing'] = json.loads(d['missing'] or '[]')
        d['correct'] = json.loads(d['correct'] or '[]')
        result.append(d)
    return result

def get_today_sessions(user_id):
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM sessions WHERE user_id = ? AND date = ? ORDER BY created_at DESC",
        (user_id, date.today().isoformat())
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]

def save_plan(user_id, plan_data):
    today = date.today().isoformat()
    conn = get_db()
    conn.execute(
        "INSERT OR REPLACE INTO plans (user_id, date, plan_json) VALUES (?, ?, ?)",
        (user_id, today, json.dumps(plan_data, ensure_ascii=False))
    )
    conn.commit()
    conn.close()

def get_today_plan(user_id):
    today = date.today().isoformat()
    conn = get_db()
    row = conn.execute("SELECT * FROM plans WHERE user_id = ? AND date = ?", (user_id, today)).fetchone()
    conn.close()
    if row:
        d = dict(row)
        d['plan_json'] = json.loads(d['plan_json'])
        return d['plan_json']
    return None

def get_text_stats(user_id, text_id):
    """最近一篇文章的历史得分"""
    conn = get_db()
    rows = conn.execute(
        "SELECT date, score FROM sessions WHERE user_id = ? AND text_id = ? ORDER BY created_at DESC LIMIT 10",
        (user_id, text_id)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]

# ── Config ──────────────────────────────────────────────
def get_config(key, default=None):
    conn = get_db()
    row = conn.execute("SELECT value FROM config WHERE key = ?", (key,)).fetchone()
    conn.close()
    return row["value"] if row else default

def set_config(key, value):
    conn = get_db()
    conn.execute("INSERT OR REPLACE INTO config (key, value) VALUES (?, ?)", (key, str(value)))
    conn.commit()
    conn.close()

# ── Review schedule ──────────────────────────────────────
def get_review_schedule(user_id, text_id):
    conn = get_db()
    row = conn.execute(
        "SELECT * FROM review_schedule WHERE user_id = ? AND text_id = ?",
        (user_id, text_id)
    ).fetchone()
    conn.close()
    return dict(row) if row else None

def get_all_review_schedules(user_id):
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM review_schedule WHERE user_id = ?", (user_id,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]

def upsert_review_schedule(user_id, text_id, next_review_date, review_count, consecutive_good, mastered, last_score):
    conn = get_db()
    conn.execute("""
        INSERT OR REPLACE INTO review_schedule
            (user_id, text_id, next_review_date, review_count, consecutive_good, mastered, last_score)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (user_id, text_id, next_review_date, review_count, consecutive_good, mastered, last_score))
    conn.commit()
    conn.close()

def get_learned_text_ids(user_id):
    """返回所有已有 review_schedule 记录的 text_id（学过至少一次的）"""
    conn = get_db()
    rows = conn.execute(
        "SELECT text_id FROM review_schedule WHERE user_id = ?", (user_id,)
    ).fetchall()
    conn.close()
    return {r["text_id"] for r in rows}
