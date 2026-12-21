import io
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

NAVY = colors.HexColor("#1B2A4A")


def _tbl(rows, widths, st_small):
    t = Table([[Paragraph(str(c), st_small) if isinstance(c, str) else c for c in r] for r in rows], colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), NAVY), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("GRID", (0, 0), (-1, -1), .4, colors.grey),
                           ("VALIGN", (0, 0), (-1, -1), "TOP"), ("FONTSIZE", (0, 0), (-1, -1), 8)]))
    return t


def proposal_pdf_bytes(company, number, version, issued_on, valid_until, client, category, assess_date, existing, lines, rationale, comparison_rows, disclosures, exception_reason):
    buf = io.BytesIO(); st = getSampleStyleSheet(); sm = st["BodyText"]; sm.fontSize = 8; sm.leading = 10
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16*mm, rightMargin=16*mm, topMargin=15*mm, bottomMargin=15*mm)
    E = [Paragraph(company, st["Title"]), Paragraph("Investment Proposal", st["Heading2"]),
         Paragraph(f"Ref <b>{number}</b> &nbsp; Version <b>{version}</b> &nbsp; Issued {issued_on} &nbsp; <b>Valid until {valid_until}</b>", sm),
         Paragraph(f"Prepared for: <b>{client.name}</b> ({client.client_code}) &nbsp; Recorded risk profile: <b>{category}</b> (assessed {assess_date})", sm), Spacer(1, 8)]
    E += [Paragraph("Your existing investments", st["Heading4"])]
    if existing:
        E.append(_tbl([["Scheme", "Folio", "Class", "Risk level", "Units", "Value (Rs)"]] + [[e["scheme"], e["folio"], e["asset_class"], e["risk_level"] or "-", e["units"], e["value"] or "-"] for e in existing],
                      [58*mm, 22*mm, 20*mm, 28*mm, 22*mm, 26*mm], sm))
    else: E.append(Paragraph("No holdings on record.", sm))
    E += [Spacer(1, 8), Paragraph("Proposed investments", st["Heading4"])]
    E.append(_tbl([["Scheme", "Risk level", "Type", "Amount (Rs)", "Fit with your profile", "Why"]] + [
        [l["scheme"], l["risk_level"] or "Not classified", l["mode"] + (f" {l['sip_frequency']}" if l["sip_frequency"] else ""), l["amount"], l["fit"], l["rationale"] or "-"] for l in lines],
        [44*mm, 24*mm, 22*mm, 22*mm, 32*mm, 32*mm], sm))
    if exception_reason:
        E += [Spacer(1, 4), Paragraph(f"<b>Note:</b> one or more proposed schemes are above the limit recorded for your risk profile. Documented reason and internal approval: {exception_reason}", sm)]
    if rationale: E += [Spacer(1, 8), Paragraph("Rationale", st["Heading4"]), Paragraph(rationale.replace("\n", "<br/>"), sm)]
    if comparison_rows:
        E += [Spacer(1, 8), Paragraph("Scheme comparison (key points)", st["Heading4"])]
        E.append(_tbl(comparison_rows, [34*mm] + [(178*mm - 34*mm) / (len(comparison_rows[0]) - 1)] * (len(comparison_rows[0]) - 1), sm))
    E += [Spacer(1, 10), Paragraph("Important disclosures", st["Heading4"]), Paragraph(disclosures.replace("\n", "<br/>"), sm), Spacer(1, 8),
          Paragraph("<b>How to respond:</b> please tell us whether you (1) agree/accept, (2) do not agree/reject, (3) need clarification, or (4) want changes. "
                    "<b>Your acceptance is not an instruction to buy, sell or switch.</b> Any transaction needs your separate, specific instruction. "
                    "If we do not hear from you the proposal simply lapses on the validity date; silence is not acceptance.", sm)]
    doc.build(E); return buf.getvalue()
