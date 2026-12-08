from django.contrib.auth.models import Permission
from django.core.management.base import BaseCommand
from accounts.models import Role
from core.models import ConfigItem

# name, scope, read_only, permission codenames
ROLES = [
    ("Super Administrator", "all", False, "*"),
    ("Administrator", "all", False, "*"),
    ("Compliance Reviewer", "all", False, ["view_client", "view_auditevent", "view_timelineevent",
                                           "view_configitem", "view_configversion", "approve_config", "view_riskassessment",
                                           "view_financialgoal", "view_financialstrength", "view_reviewrecord", "view_reviewactionpoint",
                                           "view_unsuitabilitycase", "view_scheme", "view_amc", "view_savedcomparison",
                                           "view_proposal", "approve_exceptions", "view_agreementissue",
                                           "view_task", "view_servicerequest", "verify_requests", "view_complaint", "view_outboundemail", "view_campaign",
                                           "approve_campaigns", "view_emailtemplate", "view_reports", "view_staff_activity"]),
    ("Relationship Manager", "own", False, ["view_client", "add_client", "change_client", "view_riskassessment", "run_assessment",
                                              "view_financialgoal", "add_financialgoal", "change_financialgoal", "view_scheme", "view_amc",
                                              "view_folio", "view_holdingsnapshot", "add_importbatch", "view_importbatch",
                                              "view_reviewrecord", "add_reviewrecord", "view_reviewactionpoint", "add_reviewactionpoint", "change_reviewactionpoint",
                                              "view_unsuitabilitycase", "manage_cases", "add_savedcomparison",
                                              "view_proposal", "manage_proposals", "manage_agreements",
                                              "view_task", "manage_tasks", "view_servicerequest", "manage_requests", "view_complaint", "manage_complaints",
                                              "view_outboundemail", "manage_comms", "view_campaign", "view_emailtemplate", "view_reports",
                                              "view_financialstrength", "add_financialstrength"]),
    ("Operations Executive", "all", False, ["view_client", "add_client", "change_client", "view_riskassessment", "view_financialgoal",
                                             "view_scheme", "add_scheme", "change_scheme", "view_amc", "add_amc", "change_amc", "view_schemedatapoint",
                                             "add_importbatch", "view_importbatch", "manage_scheme_data", "view_folio", "add_folio",
                                             "change_folio", "view_holdingsnapshot", "view_reviewrecord", "view_reviewactionpoint",
                                             "view_unsuitabilitycase", "manage_cases", "add_savedcomparison",
                                             "view_proposal", "manage_proposals", "manage_agreements",
                                             "view_task", "manage_tasks", "view_servicerequest", "manage_requests", "verify_requests", "view_complaint",
                                             "manage_complaints", "view_outboundemail", "manage_comms", "view_campaign", "view_emailtemplate", "view_reports"]),
    ("Read-only Auditor", "all", True, ["view_client", "view_auditevent", "view_timelineevent",
                                         "view_configitem", "view_configversion", "view_riskassessment", "view_financialgoal",
                                         "view_financialstrength", "view_scheme", "view_folio", "view_holdingsnapshot", "view_importbatch", "view_reviewrecord",
                                         "view_reviewactionpoint", "view_unsuitabilitycase", "view_savedcomparison", "view_proposal", "view_agreementissue", "view_task", "view_servicerequest",
                                         "view_complaint", "view_outboundemail", "view_campaign", "view_reports", "view_staff_activity"]),
]

CONFIG = [
    ("numbering.client_id", "Client ID format", "numbering", False),
    ("risk.score_bands", "Risk score bands and categories", "risk", True),
    ("risk.questionnaire", "Risk questionnaire", "risk", True),
    ("unsuitability.matrix", "Unsuitability mismatch matrix", "unsuitability", True),
    ("workflow.stages", "Lifecycle stages and statuses", "workflow", True),
    ("risk.age_fallback", "Age-based fallback rules", "risk", True),
    ("risk.settings", "Risk settings (reassessment period, report disclaimer)", "risk", True),
    ("goals.types", "Financial goal types", "goals", False),
    ("goals.strength_rules", "Financial strength thresholds", "goals", True),
    ("documents.types", "Document types", "documents", False),
    ("documents.upload_rules", "Upload rules", "documents", True),
    ("onboarding.checklists", "Onboarding checklists", "onboarding", True),
    ("imports.mappings", "Import column mappings", "imports", True),
    ("schemes.asset_class_map", "Scheme category to asset class mapping", "schemes", False),
    ("portfolio.settings", "Portfolio settings (NAV freshness days)", "portfolio", False),
    ("reviews.settings", "Annual review settings (financial year start month)", "reviews", False),
    ("unsuitability.letter_template", "Unsuitability letter wording", "unsuitability", True),
    ("schemes.settings", "Scheme data freshness (days)", "schemes", False),
    ("proposals.disclosures", "Proposal disclosures", "proposals", True),
    ("proposals.settings", "Proposal settings (validity days)", "proposals", False),
    ("agreements.templates", "Agreement templates", "agreements", True),
    ("tasks.rules", "Automatic task rules", "tasks", True),
    ("servicereq.settings", "Service request and complaint settings", "servicereq", True),
    ("comms.settings", "Email settings and consent rules", "comms", True),
    ("dashboard.settings", "Dashboard widgets", "dashboard", False),
    ("portal.settings", "Client portal / secure link settings", "portal", False),
    ("branding.company", "Company branding", "branding", False),
    ("disclosures.consent_text", "Consent and disclosure wording", "disclosures", True),
]


class Command(BaseCommand):
    help = "Seed default roles and config items (safe to re-run)."

    def handle(self, *a, **kw):
        for name, scope, ro, perms in ROLES:
            r, _ = Role.objects.get_or_create(name=name, defaults=dict(is_system=True, client_scope=scope, read_only=ro))
            codes = Permission.objects.all() if perms == "*" else Permission.objects.filter(codename__in=perms)
            r.group.permissions.set(codes)
        for key, title, domain, appr in CONFIG:
            ConfigItem.objects.get_or_create(key=key, defaults=dict(title=title, domain=domain, requires_approval=appr))
        from comms.models import EmailTemplate
        for key, name, cat, subj, body in EMAIL_TEMPLATES:
            EmailTemplate.objects.get_or_create(key=key, defaults=dict(name=name, category=cat, subject=subj, body=body))
        self.stdout.write(self.style.SUCCESS("Defaults seeded."))


EMAIL_TEMPLATES = [
    ("portfolio_review", "Portfolio review invitation", "portfolio_review", "Your annual portfolio review - {company}",
     "Dear {first_name},\n\nIt is time for your annual portfolio review. Please reply with a convenient time and we will go through your investments, goals and risk profile together.\n\nRegards,\n{rm_name}\n{company}"),
    ("birthday", "Birthday greeting", "birthday", "Happy birthday, {first_name}!",
     "Dear {first_name},\n\nWishing you a very happy birthday and a healthy year ahead.\n\nWarm regards,\n{company}"),
    ("newsletter_generic", "Market newsletter (sample)", "newsletter", "Market update - {today}",
     "Dear {first_name},\n\n[Write the market update here. Do not promise or imply returns. Include required risk wording.]\n\nRegards,\n{company}"),
    ("proposal_share", "Share a proposal", "proposal", "Investment proposal {proposal_number} for your review",
     "Dear {first_name},\n\nPlease find attached investment proposal {proposal_number} ({title}). It is valid until {valid_until}.\n\nYou can tell us whether you agree, do not agree, need clarification or want changes. Please note that agreeing to a proposal is not an instruction to invest; any transaction needs your separate, specific instruction.\n\nRegards,\n{rm_name}\n{company}"),
    ("unsuitability_notice", "Unsuitability letter cover note", "unsuitability", "Important information about your investments ({case_number})",
     "Dear {first_name},\n\nPlease read the attached letter about some of your investments and your recorded risk profile. It is for your information and is not an instruction to buy, sell or switch anything.\n\nPlease reply to let us know your response.\n\nRegards,\n{rm_name}\n{company}"),
    ("follow_up", "Follow-up reminder", "follow_up", "Following up - {company}",
     "Dear {first_name},\n\nThis is a gentle reminder about our earlier message. Please let us know if you have any questions.\n\nRegards,\n{rm_name}\n{company}"),
    ("agreement_share", "Share an agreement", "agreement", "Agreement {agreement_reference} for your review",
     "Dear {first_name},\n\nPlease find attached agreement {agreement_reference}. Please read it and tell us whether you agree, or if you have any questions.\n\nRegards,\n{rm_name}\n{company}"),
    ("service_request_update", "Service request update", "service_request", "Update on your request {request_number}",
     "Dear {first_name},\n\nYour request {request_number} is now: {request_status}.\n\nRegards,\n{rm_name}\n{company}"),
]
