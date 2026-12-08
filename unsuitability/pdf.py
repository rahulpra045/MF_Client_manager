import io
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle


def letter_pdf_bytes(company, reference, date_text, subject, body, items):
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=20*mm, rightMargin=20*mm, topMargin=18*mm, bottomMargin=18*mm)
    st = getSampleStyleSheet(); small = st["BodyText"]; small.fontSize = 8.5
    els = [Paragraph(company, st["Title"]), Paragraph(f"Ref: {reference} &nbsp;&nbsp; Date: {date_text}", st["Normal"]), Spacer(1, 8),
           Paragraph(f"<b>{subject}</b>", st["Heading4"])]
    paras = body.split("\n\n")
    before, after = paras[:2], paras[2:]
    for p in before: els += [Paragraph(p.replace("\n", "<br/>"), st["BodyText"]), Spacer(1, 4)]
    rows = [["Scheme", "Folio", "Scheme risk level", "Highest level for your profile", "Value (Rs)"]]
    for i in items:
        rows.append([Paragraph(i["scheme"], small), i["folio"], i["scheme_risk_level"], i["max_allowed_level"], i["value"] or "-"])
    t = Table(rows, colWidths=[62*mm, 24*mm, 28*mm, 32*mm, 24*mm], repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1B2A4A")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                           ("GRID", (0, 0), (-1, -1), .4, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 8.5), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    els += [t, Spacer(1, 8)]
    for p in after: els += [Paragraph(p.replace("\n", "<br/>"), st["BodyText"]), Spacer(1, 4)]
    doc.build(els)
    return buf.getvalue()
