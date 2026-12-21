"""Configurable scoring engine. Pure functions + defaults; no hidden rules."""
from core.services import get_config
from core.models import ConfigItem

# SAMPLE questionnaire (replace via Administration > Config > risk.questionnaire).
DEFAULT_QUESTIONNAIRE = {
    "sections": [
        {"code": "tolerance", "title": "Risk tolerance"},
        {"code": "capacity", "title": "Risk capacity"},
        {"code": "objective", "title": "Investment objective and horizon"},
    ],
    "questions": [
        {"code": "t1", "section": "tolerance", "text": "If your portfolio fell 20% in three months, what would you do?", "options": [
            {"label": "Sell everything", "score": 0}, {"label": "Sell some", "score": 1},
            {"label": "Hold and wait", "score": 2}, {"label": "Invest more", "score": 3}]},
        {"code": "t2", "section": "tolerance", "text": "How would you describe your investing experience?", "options": [
            {"label": "None", "score": 0}, {"label": "Fixed deposits / savings only", "score": 1},
            {"label": "Some mutual funds", "score": 2}, {"label": "Equity / mutual funds for 5+ years", "score": 3}]},
        {"code": "t3", "section": "tolerance", "text": "Which return and loss profile do you prefer?", "options": [
            {"label": "Stable, no loss", "score": 0}, {"label": "Small gains, small loss", "score": 1},
            {"label": "Moderate gains, moderate loss", "score": 2}, {"label": "High gains, high loss possible", "score": 3}]},
        {"code": "c1", "section": "capacity", "text": "What share of your income is committed to EMIs?", "options": [
            {"label": "Above 50%", "score": 0}, {"label": "30-50%", "score": 1},
            {"label": "10-30%", "score": 2}, {"label": "Below 10% / none", "score": 3}]},
        {"code": "c2", "section": "capacity", "text": "How many months of expenses do you hold as emergency funds?", "options": [
            {"label": "Less than 3", "score": 0}, {"label": "3-6", "score": 1},
            {"label": "6-12", "score": 2}, {"label": "More than 12", "score": 3}]},
        {"code": "c3", "section": "capacity", "text": "How stable is your income?", "options": [
            {"label": "Irregular", "score": 0}, {"label": "Somewhat stable", "score": 1},
            {"label": "Stable", "score": 2}, {"label": "Very stable with growth", "score": 3}]},
        {"code": "c4", "section": "capacity", "text": "How many dependants rely on your income?", "options": [
            {"label": "4 or more", "score": 0}, {"label": "3", "score": 1}, {"label": "1-2", "score": 2}, {"label": "None", "score": 3}]},
        {"code": "o1", "section": "objective", "text": "What is your main investment horizon?", "options": [
            {"label": "Under 1 year", "score": 0}, {"label": "1-3 years", "score": 1},
            {"label": "3-7 years", "score": 2}, {"label": "More than 7 years", "score": 3}]},
        {"code": "o2", "section": "objective", "text": "What is your primary objective?", "options": [
            {"label": "Capital protection", "score": 0}, {"label": "Regular income", "score": 1},
            {"label": "Balanced growth", "score": 2}, {"label": "Maximum long-term growth", "score": 3}]},
        {"code": "o3", "section": "objective", "text": "How soon might you need to withdraw a large part of this money?", "options": [
            {"label": "Within a year", "score": 0}, {"label": "1-3 years", "score": 1},
            {"label": "3-5 years", "score": 2}, {"label": "Not needed for 5+ years", "score": 3}]},
    ],
}

# Bands follow the Firm's existing TCG matrix: <=8, >8-12, >12-18, >18-22, >22.
DEFAULT_BANDS = {"bands": [
    {"label": "Conservative", "upto": 8}, {"label": "Moderately Conservative", "upto": 12},
    {"label": "Moderate", "upto": 18}, {"label": "Moderately Aggressive", "upto": 22},
    {"label": "Aggressive", "upto": None}]}

# Used ONLY when full profiling cannot be completed (documented exception), never to override a completed profile.
DEFAULT_AGE_FALLBACK = {"rules": [
    {"min_age": 0, "max_age": 17, "category": None, "note": "Minor: no individual profiling; transact via guardian"},
    {"min_age": 18, "max_age": 50, "category": "Aggressive"},
    {"min_age": 51, "max_age": 65, "category": "Moderately Aggressive"},
    {"min_age": 66, "max_age": 200, "category": "Moderate"}]}

DEFAULT_SETTINGS = {"reassess_after_months": 12,
                    "disclaimer": "This risk profile reflects information provided by the client on the assessment date. "
                                  "It does not guarantee returns, is not an instruction to transact, and must be reassessed "
                                  "when circumstances change."}


def questionnaire(): return get_config("risk.questionnaire", DEFAULT_QUESTIONNAIRE)
def bands(): return get_config("risk.score_bands", DEFAULT_BANDS)
def age_fallback(): return get_config("risk.age_fallback", DEFAULT_AGE_FALLBACK)
def settings_cfg(): return {**DEFAULT_SETTINGS, **(get_config("risk.settings", {}) or {})}


def version_of(key):
    try:
        v = ConfigItem.objects.get(key=key).current()
        return v.version if v else 0   # 0 = built-in default
    except ConfigItem.DoesNotExist:
        return 0


def max_score(q):
    return sum(max(o["score"] for o in x["options"]) * float(x.get("weight", 1)) for x in q["questions"])


def categorise(total, band_cfg):
    for b in band_cfg["bands"]:
        if b["upto"] is None or total <= b["upto"]:
            return b["label"]


def score(answers, q, band_cfg):
    """answers: {question_code: option_label}. Returns detail dict. Raises ValueError if incomplete/invalid."""
    detail, section_scores, total = [], {}, 0.0
    for x in q["questions"]:
        label = answers.get(x["code"])
        opt = next((o for o in x["options"] if o["label"] == label), None)
        if opt is None:
            raise ValueError(f"Question {x['code']} is unanswered or has an invalid answer.")
        pts = opt["score"] * float(x.get("weight", 1))
        total += pts
        section_scores[x["section"]] = section_scores.get(x["section"], 0) + pts
        detail.append({"code": x["code"], "section": x["section"], "question": x["text"],
                       "answer": label, "score": opt["score"], "weight": float(x.get("weight", 1))})
    return {"total": round(total, 2), "section_scores": section_scores, "answers": detail,
            "category": categorise(total, band_cfg)}


def scale_bands(old_q, new_q, old_bands):
    """Remap helper: when questions change, scale band limits by the change in maximum possible score."""
    old_max, new_max = max_score(old_q), max_score(new_q)
    f = (new_max / old_max) if old_max else 1
    return {"bands": [{"label": b["label"], "upto": None if b["upto"] is None else round(b["upto"] * f, 1)}
                      for b in old_bands["bands"]]}, f


def age_category(age):
    for r in age_fallback()["rules"]:
        if r["min_age"] <= age <= r["max_age"]:
            return r.get("category"), r.get("note", "")
    return None, ""
