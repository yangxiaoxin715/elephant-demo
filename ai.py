import os
import json
from openai import OpenAI

def _get_client():
    key = os.environ.get("DEEPSEEK_API_KEY", "")
    if not key:
        return None
    return OpenAI(api_key=key, base_url="https://api.deepseek.com")

def compare_recall(original_text: str, recall_text: str) -> dict:
    """
    对比原文和回忆内容，返回分析结果。
    返回: {score, correct, errors, missing, feedback}
    """
    if not recall_text.strip():
        lines = [l for l in original_text.strip().split('\n') if l.strip()]
        return {
            "score": 0,
            "correct": [],
            "errors": [],
            "missing": lines,
            "feedback": "你还没有输入任何内容，试试从头回忆一下吧！"
        }

    client = _get_client()
    if not client:
        return {
            "score": 50,
            "correct": [],
            "errors": [],
            "missing": [],
            "feedback": "未设置 DEEPSEEK_API_KEY，无法自动分析。请对照原文自行检查。"
        }

    prompt = f"""你是一个语文背诵检测助手。请对比原文和学生的回忆内容，给出详细分析。

【原文】
{original_text}

【学生回忆】
{recall_text}

请按行（句）对比分析，返回严格的 JSON 格式（不要有其他文字）：

{{
  "score": <0-100的整数，根据正确率计算>,
  "correct": ["正确的句子1", "正确的句子2"],
  "errors": [
    {{"original": "原文句子", "recalled": "学生写的", "diff": "具体哪个字写错了"}}
  ],
  "missing": ["完全遗漏的句子1", "完全遗漏的句子2"],
  "feedback": "一句鼓励性的总结，指出最需要加强的地方"
}}

评分标准：
- 句子完全正确：该句满分
- 有错别字：该句扣50%
- 完全遗漏：0分
- 顺序错误但内容正确：扣20%
- 总分 = (满分句数*1 + 有错句数*0.5) / 总句数 * 100"""

    try:
        response = client.chat.completions.create(
            model="deepseek-chat",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,
            max_tokens=2000,
            timeout=40,
        )
        content = response.choices[0].message.content.strip()
        if content.startswith("```"):
            content = content.split("```")[1]
            if content.startswith("json"):
                content = content[4:]
        return json.loads(content)
    except Exception as e:
        print(f"AI 分析失败: {e}")
        return {
            "score": 50,
            "correct": [],
            "errors": [],
            "missing": [],
            "feedback": f"AI 分析暂时不可用（{str(e)[:50]}），请对照原文自行检查。"
        }


def generate_plan(texts_info: list, recent_sessions: list) -> dict:
    """
    根据历史背诵记录生成明日计划。
    texts_info: [{id, title, type}]
    recent_sessions: [{text_id, date, score}]
    返回: {review: [text_ids], new_: [text_ids], reason: "..."}
    """
    # 统计各篇文章的平均得分
    scores_by_text = {}
    for s in recent_sessions:
        tid = s['text_id']
        if tid not in scores_by_text:
            scores_by_text[tid] = []
        if s.get('score') is not None:
            scores_by_text[tid].append(s['score'])

    studied_ids = set(scores_by_text.keys())
    all_ids = {t['id'] for t in texts_info}
    new_ids = all_ids - studied_ids

    # 简单规则：得分 < 80 的需要复习
    review_ids = [
        tid for tid, scores in scores_by_text.items()
        if scores and (sum(scores) / len(scores)) < 80
    ]

    client = _get_client()
    if not client:
        return {
            "review": review_ids[:2],
            "new": list(new_ids)[:1],
            "reason": "规则模式：得分低于80分的篇目安排复习，未学篇目安排新学。"
        }

    # 构建 prompt
    text_map = {t['id']: t['title'] for t in texts_info}
    history_str = ""
    for tid, scores in scores_by_text.items():
        avg = sum(scores) / len(scores) if scores else 0
        history_str += f"- 《{text_map.get(tid, f'文章{tid}')}》：平均得分 {avg:.0f}分（共练习{len(scores)}次）\n"

    if not history_str:
        history_str = "尚无历史记录，所有篇目均为新学内容。"

    new_titles = [text_map[i] for i in new_ids if i in text_map]

    prompt = f"""你是一个学习计划助手，帮助初一学生安排每天的语文背诵计划（每天10-15分钟）。

【历史背诵记录】
{history_str}

【尚未学习的篇目】
{', '.join(f'《{t}》' for t in new_titles) if new_titles else '无（已全部学习过）'}

请安排明天的背诵计划。规则：
1. 得分低于80分的篇目优先安排复习
2. 每天复习不超过2篇，新学不超过1篇
3. 总时间控制在15分钟内

返回严格的 JSON（不要其他文字）：
{{
  "review": [<需要复习的text_id列表，最多2个>],
  "new": [<新学的text_id列表，最多1个>],
  "reason": "一句话说明安排理由"
}}"""

    try:
        response = client.chat.completions.create(
            model="deepseek-chat",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,
            max_tokens=500,
        )
        content = response.choices[0].message.content.strip()
        if content.startswith("```"):
            content = content.split("```")[1]
            if content.startswith("json"):
                content = content[4:]
        result = json.loads(content)
        return result
    except Exception as e:
        print(f"计划生成失败: {e}")
        return {
            "review": review_ids[:2],
            "new": list(new_ids)[:1],
            "reason": "AI 计划生成失败，使用默认规则安排。"
        }
