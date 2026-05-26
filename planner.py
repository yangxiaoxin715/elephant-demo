"""
三规则计划系统
规则1：固定顺序新学，每2天学一篇新课文
规则2：按得分决定复习间隔：<70→明天, 70-85→3天, >85→7天，连续两次≥85→已掌握
规则3：每日上限：1篇新学 + 最多2篇复习
"""

from datetime import date, timedelta
import db

# 复习间隔（天）
INTERVAL_FAIL = 1      # 得分 < 70
INTERVAL_OK = 3        # 得分 70-85
INTERVAL_GOOD = 7      # 得分 > 85
NEW_TEXT_EVERY = 2     # 每N天学一篇新课文
MAX_REVIEW = 2         # 每天最多复习篇数
MAX_NEW = 1            # 每天最多新学篇数


def _score_to_interval(score):
    if score >= 100:
        return INTERVAL_GOOD
    elif score >= 70:
        return INTERVAL_OK
    else:
        return INTERVAL_FAIL


def update_review_after_session(user_id, text_id, score):
    """某篇文章背完后，更新复习计划。"""
    today = date.today().isoformat()
    rec = db.get_review_schedule(user_id, text_id)

    if rec is None:
        # 第一次学这篇
        review_count = 1
        consecutive_good = 1 if score >= 100 else 0
    else:
        review_count = rec["review_count"] + 1
        if score >= 100:
            consecutive_good = rec["consecutive_good"] + 1
        else:
            consecutive_good = 0  # 连续计数重置

    # 连续三次≥100 → 已掌握（通关）
    mastered = 1 if consecutive_good >= 3 else 0

    interval = _score_to_interval(score)
    next_review = (date.today() + timedelta(days=interval)).isoformat()

    db.upsert_review_schedule(
        user_id=user_id,
        text_id=text_id,
        next_review_date=next_review,
        review_count=review_count,
        consecutive_good=consecutive_good,
        mastered=mastered,
        last_score=score,
    )


def _get_next_new_text_id(user_id, all_text_ids):
    """按固定顺序，找到下一篇还没进入 review_schedule 的课文。"""
    learned = db.get_learned_text_ids(user_id)
    for tid in all_text_ids:
        if tid not in learned:
            return tid
    return None  # 全部学完


def _should_introduce_new_today(user_id, all_text_ids):
    """判断今天是否应该引入新课文（每 NEW_TEXT_EVERY 天一篇）。"""
    semester_start_str = db.get_config("semester_start")
    if not semester_start_str:
        # 还没设置，默认今天就开始
        db.set_config("semester_start", date.today().isoformat())
        semester_start_str = date.today().isoformat()

    semester_start = date.fromisoformat(semester_start_str)
    today = date.today()
    days_elapsed = (today - semester_start).days

    # 每 NEW_TEXT_EVERY 天引入一篇
    # 第0天学第1篇，第2天学第2篇，第4天学第3篇...
    learned_count = len(db.get_learned_text_ids(user_id))
    expected_new_count = days_elapsed // NEW_TEXT_EVERY + 1

    return learned_count < expected_new_count


def get_today_plan(user_id, all_text_ids):
    """
    生成今日计划，返回：
    {
      "review": [text_id, ...],   # 今日复习
      "new": [text_id, ...],      # 今日新学
      "reason": "说明文字",
      "next_reviews": {text_id: "YYYY-MM-DD", ...}  # 各篇下次复习日期
    }
    """
    today = date.today().isoformat()
    schedules = db.get_all_review_schedules(user_id)

    # 今日到期复习（未掌握且 next_review_date <= 今天）
    due_reviews = [
        s for s in schedules
        if not s["mastered"] and s["next_review_date"] and s["next_review_date"] <= today
    ]
    # 按紧迫程度排序：逾期越多天越优先，其次按得分低的优先
    due_reviews.sort(key=lambda s: (s["next_review_date"], s["last_score"] or 100))

    review_ids = [s["text_id"] for s in due_reviews[:MAX_REVIEW]]

    # 今日新学
    new_ids = []
    if _should_introduce_new_today(user_id, all_text_ids):
        next_new = _get_next_new_text_id(user_id, all_text_ids)
        if next_new and next_new not in review_ids:
            new_ids = [next_new]

    # 生成下次复习提示（已有 schedule 的所有课文）
    next_reviews = {}
    for s in schedules:
        if s["mastered"]:
            next_reviews[s["text_id"]] = "已掌握"
        elif s["next_review_date"]:
            next_reviews[s["text_id"]] = s["next_review_date"]

    # 生成说明文字
    parts = []
    if new_ids:
        parts.append("新学1篇")
    if review_ids:
        parts.append(f"复习{len(review_ids)}篇")
    if not parts:
        parts.append("今日无任务，可自由练习")

    mastered_count = sum(1 for s in schedules if s["mastered"])
    reason = "、".join(parts)
    if mastered_count:
        reason += f"（已掌握{mastered_count}篇）"

    return {
        "review": review_ids,
        "new": new_ids,
        "reason": reason,
        "next_reviews": next_reviews,
    }
