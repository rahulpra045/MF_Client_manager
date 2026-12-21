import io
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from django.core.files.base import ContentFile
from core.services import get_config
from . import scoring

NAVY = colors.HexColor("#1B2A4A")


def risk_report_pdf(a):
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18*mm, rightMargin=18*mm, topMargin=16*mm, bottomMargin=16*mm)
    st = getSampleStyleSheet(); small = st["BodyText"]; small.fontSize = 8.5
    c = a.client
    name = get_config("branding.company", {"name": "Services Pvt Ltd"})["name"]
    els = [Paragraph(name, st["Title"]), Paragraph("Risk Profile Report", st["Heading2"])]
    head = [["Client", f"{c.name} ({c.client_code})"], ["PAN", c.masked_pan],
            ["Assessment", f"Version {a.version} - {a.assessed_at:%d %b %Y}"],
            ["Method", "Full questionnaire" if a.mode == "full" else f"Age-based fallback - {a.fallback_reason}"],
            ["Assessed by", getattr(a.assessed_by, "username", "")],
            ["Reassessment due", f"{a.reassess_due:%d %b %Y}" if a.reassess_due else "-"]]
    t = Table(head, colWidths=[40*mm, 125*mm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F2F2F2")), ("GRID", (0, 0), (-1, -1), .4, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 9)]))
    els += [t, Spacer(1, 8), Paragraph(f"<b>Risk category: {a.category}</b>" + (f" &nbsp; (score {a.total_score:g})" if a.total_score is not None else ""), st["Heading3"])]
    if a.mode == "full":
        secs = {s["code"]: s["title"] for s in a.questionnaire_snapshot.get("sections", [])}
        rows = [["Section", "Score"]] + [[secs.get(k, k), f"{v:g}"] for k, v in a.section_scores.items()]
        t2 = Table(rows, colWidths=[110*mm, 30*mm])
        t2.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), NAVY), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("GRID", (0, 0), (-1, -1), .4, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 9)]))
        els += [t2, Spacer(1, 8), Paragraph("Responses", st["Heading3"])]
        rows = [["Question", "Answer", "Score"]] + [[Paragraph(x["question"], small), Paragraph(x["answer"], small), f"{x['score']:g}"] for x in a.answers]
        t3 = Table(rows, colWidths=[95*mm, 55*mm, 15*mm], repeatRows=1)
        t3.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), NAVY), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("GRID", (0, 0), (-1, -1), .4, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 9), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        els.append(t3)
    prev, rows = None, [["Category", "Score range"]]
    for b in a.bands_snapshot["bands"]:
        rng = f"above {prev:g}" if b["upto"] is None else (f"up to {b['upto']:g}" if prev is None else f"above {prev:g} to {b['upto']:g}")
        rows.append([b["label"], rng]); prev = b["upto"]
    els += [Spacer(1, 8), Paragraph("Category scale used", st["Heading3"])]
    t4 = Table(rows, colWidths=[80*mm, 60*mm]); t4.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), .4, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 9)]))
    els += [t4, Spacer(1, 10), Paragraph(scoring.settings_cfg()["disclaimer"], small)]
    doc.build(els)
    return ContentFile(buf.getvalue(), name=f"risk_profile_{c.client_code}_v{a.version}.pdf")
