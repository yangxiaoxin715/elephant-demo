import json
import os
from datetime import date
from flask import Flask, render_template, request, jsonify, redirect, url_for, session

# 自动加载 .env 文件
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

import db
import ai
import planner

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'dev-secret-change-in-prod')

# 加载课文库
with open("data/texts.json", "r", encoding="utf-8") as f:
    TEXTS_DATA = json.load(f)["texts"]

TEXTS_MAP = {t["id"]: t for t in TEXTS_DATA}


# ── 账号密码表（从环境变量加载）──────────────────────────
def load_accounts():
    raw = os.environ.get('USER_ACCOUNTS', '')
    accounts = {}
    for item in raw.split(','):
        item = item.strip()
        if ':' in item:
            user, pwd = item.split(':', 1)
            accounts[user.strip()] = pwd.strip()
    return accounts


# ── 登录保护 ──────────────────────────────────────────────
@app.before_request
def require_login():
    if request.endpoint in ('login', 'logout', 'static'):
        return
    if 'user_id' not in session:
        return redirect(url_for('login'))


@app.route('/login', methods=['GET', 'POST'])
def login():
    error = None
    if request.method == 'POST':
        user = request.form.get('user', '').strip()
        pwd = request.form.get('pwd', '').strip()
        accounts = load_accounts()
        if not user or not pwd:
            error = '请输入账号和密码'
        elif accounts.get(user) != pwd:
            error = '账号或密码错误'
        else:
            session['user_id'] = user
            return redirect(url_for('index'))
    return render_template('login.html', error=error)


@app.route('/logout')
def logout():
    session.pop('user_id', None)
    return redirect(url_for('login'))


# ── 核心逻辑 ──────────────────────────────────────────────
def get_or_create_plan(user_id):
    """获取今日计划（基于三规则，缓存到 plans 表避免重复计算）。"""
    cached = db.get_today_plan(user_id)
    if cached:
        return cached

    all_ids = [t["id"] for t in TEXTS_DATA]
    plan = planner.get_today_plan(user_id, all_ids)
    db.save_plan(user_id, plan)
    return plan


@app.route("/")
def index():
    user_id = session['user_id']
    plan = get_or_create_plan(user_id)
    today_sessions = db.get_today_sessions(user_id)
    done_ids = {s["text_id"] for s in today_sessions}

    review_texts = [TEXTS_MAP[i] for i in plan.get("review", []) if i in TEXTS_MAP]
    new_texts = [TEXTS_MAP[i] for i in plan.get("new", []) if i in TEXTS_MAP]

    # 进度统计
    schedules = db.get_all_review_schedules(user_id)
    mastered_ids = {s["text_id"] for s in schedules if s["mastered"]}
    learning_ids = {s["text_id"] for s in schedules if not s["mastered"]}
    total = len(TEXTS_DATA)
    progress = {
        "total": total,
        "mastered": len(mastered_ids),
        "learning": len(learning_ids),
        "not_started": total - len(mastered_ids) - len(learning_ids),
        "pct": round((len(mastered_ids) + len(learning_ids)) / total * 100) if total else 0,
    }

    return render_template(
        "index.html",
        review_texts=review_texts,
        new_texts=new_texts,
        plan_reason=plan.get("reason", ""),
        done_ids=done_ids,
        today=date.today().strftime("%Y年%m月%d日"),
        all_texts=TEXTS_DATA,
        mastered_ids=mastered_ids,
        learning_ids=learning_ids,
        progress=progress,
        current_user=user_id,
    )


@app.route("/session/<int:text_id>")
def session_view(text_id):
    user_id = session['user_id']
    text = TEXTS_MAP.get(text_id)
    if not text:
        return redirect(url_for("index"))

    rec = db.get_review_schedule(user_id, text_id)
    stats = db.get_text_stats(user_id, text_id)  # [{date, score}, ...]

    # 计算历史最佳星级
    best_score = max((s["score"] for s in stats), default=None)
    if best_score is None:
        best_stars = None
    elif best_score >= 90:
        best_stars = 3
    elif best_score >= 70:
        best_stars = 2
    else:
        best_stars = 1

    text_status = {
        "count": len(stats),
        "last_score": stats[0]["score"] if stats else None,
        "best_stars": best_stars,
        "next_review": rec["next_review_date"] if rec and not rec["mastered"] else None,
        "mastered": rec["mastered"] if rec else False,
    }

    return render_template("session.html", text=text, text_status=text_status)


@app.route("/session/<int:text_id>/recall", methods=["POST"])
def recall(text_id):
    user_id = session['user_id']
    text = TEXTS_MAP.get(text_id)
    if not text:
        return jsonify({"error": "文章不存在"}), 404

    data = request.json
    recall_text = data.get("recall_text", "")
    time_spent = data.get("time_spent", 0)

    # 调用 AI 对比
    result = ai.compare_recall(text["content"], recall_text)

    # 存数据库
    session_id = db.save_session(
        user_id=user_id,
        text_id=text_id,
        recall_text=recall_text,
        score=result.get("score", 0),
        feedback=result.get("feedback", ""),
        errors=result.get("errors", []),
        missing=result.get("missing", []),
        correct=result.get("correct", []),
        time_spent=time_spent,
    )

    # 更新复习计划
    planner.update_review_after_session(user_id, text_id, result.get("score", 0))

    return jsonify({"session_id": session_id, "result": result})


@app.route("/result/<int:session_id>")
def result(session_id):
    user_id = session['user_id']
    session_data = db.get_session(session_id)
    if not session_data:
        return redirect(url_for("index"))

    text = TEXTS_MAP.get(session_data["text_id"])

    # 今日剩余任务（排除刚完成的）
    today_done = {s["text_id"] for s in db.get_today_sessions(user_id)}
    plan = get_or_create_plan(user_id)
    remaining_review = [TEXTS_MAP[i] for i in plan.get("review", []) if i in TEXTS_MAP and i not in today_done]
    remaining_new = [TEXTS_MAP[i] for i in plan.get("new", []) if i in TEXTS_MAP and i not in today_done]

    # 本篇下次复习日期
    rec = db.get_review_schedule(user_id, session_data["text_id"])
    next_review_date = None
    if rec:
        if rec["mastered"]:
            next_review_date = "已掌握，考前再复习"
        else:
            next_review_date = rec["next_review_date"]

    return render_template(
        "result.html",
        session=session_data,
        text=text,
        review_texts=remaining_review,
        new_texts=remaining_new,
        plan_reason=plan.get("reason", ""),
        next_review_date=next_review_date,
    )


@app.route("/plan/refresh", methods=["POST"])
def refresh_plan():
    """强制重新生成今日计划"""
    user_id = session['user_id']
    conn = db.get_db()
    conn.execute("DELETE FROM plans WHERE user_id = ? AND date = ?", (user_id, date.today().isoformat()))
    conn.commit()
    conn.close()
    return redirect(url_for("index"))


@app.route("/stats/<int:text_id>")
def stats(text_id):
    user_id = session['user_id']
    history = db.get_text_stats(user_id, text_id)
    text = TEXTS_MAP.get(text_id)
    return jsonify({"text": text["title"] if text else "", "history": history})


if __name__ == "__main__":
    db.init_db()
    port = int(os.environ.get("PORT", 5001))
    print("\n🐘 大象背诵 已启动！")
    print(f"   打开浏览器访问：http://localhost:{port}\n")
    app.run(debug=False, host="0.0.0.0", port=port)
