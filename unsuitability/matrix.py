from core.services import get_config
from core.models import ConfigItem
from schemes.models import RISK_LEVELS

# PROPOSED DEFAULT (conservative). Replace through Administration > Config items > unsuitability.matrix (needs approval).
DEFAULT_MATRIX = {
    "max_risk_level": {"Conservative": "Low to Moderate", "Moderately Conservative": "Moderate", "Moderate": "Moderately High",
                       "Moderately Aggressive": "High", "Aggressive": "Very High"},
    "severity_by_gap": [{"min_gap": 1, "label": "Low"}, {"min_gap": 2, "label": "Medium"}, {"min_gap": 3, "label": "High"}],
    "overdue_days": 15,
}
DEFAULT_LETTER = {
    "subject": "Important: some of your investments may not match your recorded risk profile ({case_number})",
    "body": ("Dear {client_name},\n\n"
             "Your risk profile on record with us (assessed on {assessment_date}) is \"{risk_category}\". "
             "On reviewing your mutual fund holdings, we found the schemes listed in the table below carry a higher scheme risk level "
             "than that profile is generally considered to accommodate.\n\n"
             "This letter is for your information. It is not an instruction to buy, sell or switch anything, and we will not change your "
             "holdings or your recorded risk profile without your separate, specific instruction.\n\n"
             "Please let us know your response using one of the following: (1) I have read this and understand the mismatch; "
             "(2) I do not agree / I have a query; (3) I would like my risk profile to be reassessed; (4) I would like to discuss exiting or switching. "
             "If we do not hear from you we will follow up with you; silence is not treated as agreement.\n\n"
             "Regards,\n{company}"),
}


def matrix(): return get_config("unsuitability.matrix", DEFAULT_MATRIX)
def letter_template(): return get_config("unsuitability.letter_template", DEFAULT_LETTER)


def matrix_version():
    try:
        v = ConfigItem.objects.get(key="unsuitability.matrix").current()
        return v.version if v else 0
    except ConfigItem.DoesNotExist: return 0


def evaluate(category, scheme_level):
    """Returns ('unmapped'|'unclassified'|'ok'|'mismatch', gap, severity, max_allowed)."""
    m = matrix()
    allowed = m["max_risk_level"].get(category)
    if allowed is None: return "unmapped", 0, "", ""
    if not scheme_level: return "unclassified", 0, "", allowed
    gap = RISK_LEVELS.index(scheme_level) - RISK_LEVELS.index(allowed)
    if gap <= 0: return "ok", gap, "", allowed
    sev = ""
    for s in m["severity_by_gap"]:
        if gap >= s["min_gap"]: sev = s["label"]
    return "mismatch", gap, sev, allowed
