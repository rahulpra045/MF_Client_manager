"""PDF generation with ReportLab (pure Python, installs cleanly on Windows)."""
import io
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from django.core.files.base import ContentFile
from core.services import get_config

NAVY = colors.HexColor("#1B2A4A")


def _branding():
    return get_config("branding.company", {"name": "Services Pvt Ltd"})


def client_profile_pdf(client):
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18*mm, rightMargin=18*mm, topMargin=18*mm, bottomMargin=18*mm)
    st = getSampleStyleSheet()
    els = [Paragraph(_branding()["name"], st["Title"]),
           Paragraph("Client Profile Summary", st["Heading2"]), Spacer(1, 6)]
    rows = [["Client ID", client.client_code], ["Name", client.name], ["Type", client.get_client_type_display()],
            ["PAN", client.masked_pan], ["Date of birth", str(client.date_of_birth or "")],
            ["Email", client.email], ["Mobile", client.mobile], ["Occupation", client.occupation],
            ["Lifecycle stage", f"{client.lifecycle_stage} ({client.stage_status})"]]
    t = Table(rows, colWidths=[45*mm, 120*mm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F2F2F2")),
                           ("TEXTCOLOR", (0, 0), (0, -1), NAVY), ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                           ("FONTSIZE", (0, 0), (-1, -1), 9), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    els += [t, Spacer(1, 10), Paragraph("Onboarding checklist", st["Heading3"])]
    items = [["Item", "Required", "Status"]] + [[i.label, "Yes" if i.required else "No", i.status]
                                                  for i in client.checklist.all()]
    t2 = Table(items, colWidths=[110*mm, 25*mm, 30*mm])
    t2.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), NAVY), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                            ("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 9)]))
    els.append(t2)
    doc.build(els)
    return ContentFile(buf.getvalue(), name=f"profile_{client.client_code}.pdf")
