"""Locked safeguards. These are code constants, NOT admin-configurable.
They encode the compliance posture of the blueprint (section 7)."""

LOCKED_SAFEGUARDS = {
    "audit_trail_always_on": True,
    "acceptance_never_executes_transaction": True,
    "risk_category_never_auto_changed": True,
    "silence_is_never_acceptance": True,
    "acknowledgement_separate_from_transaction": True,
    "history_never_overwritten": True,
}

# Config keys an admin may never create or override.
FORBIDDEN_CONFIG_KEYS = set(LOCKED_SAFEGUARDS) | {
    "auto_execute_on_acceptance", "auto_change_risk_category", "treat_silence_as_acceptance",
}
