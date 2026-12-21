import io
from datetime import date
from core.services import get_config

FIELD_LABELS = [("nav", "NAV"), ("expense_ratio", "Expense ratio (%)"), ("aum_cr", "AUM (Rs crore)"), ("fund_manager", "Fund manager"),
                ("return_1y", "Return 1Y (%)"), ("return_3y", "Return 3Y (%)"), ("return_5y", "Return 5Y (%)"),
                ("return_since_inception", "Return since inception (%)"), ("exit_load", "Exit load"), ("min_investment", "Minimum investment"),
                ("portfolio_turnover", "Portfolio turnover"), ("top_holdings", "Top holdings"), ("sector_allocation", "Sector allocation"),
                ("portfolio_composition", "Portfolio composition")]


def build(schemes, client=None):
    """Side-by-side rows. Every data value carries source + effective date + stale flag."""
    stale_days = (get_config("schemes.settings", {}) or {}).get("stale_days", 120)
    nav_days = (get_config("portfolio.settings", {}) or {}).get("nav_stale_days", 5)
    rows = [{"label": "AMC", "cells": [{"text": s.amc.name} for s in schemes]},
            {"label": "Category", "cells": [{"text": s.category or "-"} for s in schemes]},
            {"label": "Asset class", "cells": [{"text": s.asset_class} for s in schemes]},
            {"label": "Plan / option", "cells": [{"text": f"{s.plan} / {s.option}"} for s in schemes]},
            {"label": "Risk-o-meter", "cells": [{"text": s.risk_level or "Not classified"} for s in schemes]},
            {"label": "Benchmark", "cells": [{"text": s.benchmark or "-"} for s in schemes]},
            {"label": "Firm risk level", "cells": [{"text": s.firm_risk_level or "-"} for s in schemes]},
            {"label": "Suggested horizon", "cells": [{"text": (f"{s.horizon_years:g} years" if s.horizon_years is not None else "-")} for s in schemes]},
            {"label": "Age suitability", "cells": [{"text": s.age_suitability or "-"} for s in schemes]},
            {"label": "On firm's eligible list", "cells": [{"text": "Yes" if s.eligible else "NO"} for s in schemes]},
            {"label": "AMFI code / ISIN", "cells": [{"text": f"{s.amfi_code or '-'} / {s.isin or '-'}"} for s in schemes]}]
    if client is not None:
        from risk.models import current_assessment
        from unsuitability import matrix as mx
        a = current_assessment(client); cells = []
        for s in schemes:
            if not a: cells.append({"text": "No risk profile on record"}); continue
            res, gap, sev, allowed = mx.evaluate(a.category, s.risk_level)
            cells.append({"text": {"ok": f"Within limit for {a.category}", "mismatch": f"Above limit for {a.category} ({sev})",
                                   "unclassified": "Scheme risk level not classified", "unmapped": "Category not in matrix"}[res]})
        rows.append({"label": f"Fit with client's risk profile", "cells": cells, "fit": True})
    for f, label in FIELD_LABELS:
        cells = []
        for s in schemes:
            p = s.latest(f)
            if not p: cells.append({"text": "-", "missing": True}); continue
            v = p.value_num.normalize() if p.value_num is not None else p.value_text
            limit = nav_days if f == "nav" else stale_days
            cells.append({"text": f"{v:f}" if hasattr(v, "as_tuple") else str(v), "source": p.source, "date": p.effective_date.isoformat(),
                          "stale": (date.today() - p.effective_date).days > limit, "num": float(p.value_num) if p.value_num is not None else None})
        rows.append({"label": label, "cells": cells, "field": f})
    return rows


def to_xlsx(title, names, rows):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    wb = Workbook(); ws = wb.active; ws.title = "Comparison"
    ws.append([title]); ws["A1"].font = Font(bold=True, size=13)
    ws.append(["Parameter"] + names)
    for c in ws[2]: c.font = Font(bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor="1B2A4A")
    for r in rows:
        ws.append([r["label"]] + [c["text"] + (f"  [{c['source']}, {c['date']}]" if c.get("source") else "") for c in r["cells"]])
    ws.column_dimensions["A"].width = 28
    for col in "BCDE": ws.column_dimensions[col].width = 42
    for row in ws.iter_rows(min_row=3):
        for c in row: c.alignment = Alignment(wrap_text=True, vertical="top")
    buf = io.BytesIO(); wb.save(buf); return buf.getvalue()


def to_pdf(company, title, names, rows):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    buf = io.BytesIO(); st = getSampleStyleSheet(); sm = st["BodyText"]; sm.fontSize = 7.5; sm.leading = 9
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=12*mm, rightMargin=12*mm, topMargin=12*mm, bottomMargin=12*mm)
    n = len(names); w = [38*mm] + [(270*mm - 38*mm) / n] * n
    data = [[Paragraph("<b>Parameter</b>", sm)] + [Paragraph(f"<b>{x}</b>", sm) for x in names]]
    for r in rows:
        data.append([Paragraph(r["label"], sm)] + [Paragraph(c["text"] + (f"<br/><font size=6 color='#777777'>{c['source']} | {c['date']}{' | OLD' if c.get('stale') else ''}</font>" if c.get("source") else ""), sm) for c in r["cells"]])
    t = Table(data, colWidths=w, repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1B2A4A")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                           ("GRID", (0, 0), (-1, -1), .3, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    doc.build([Paragraph(company, st["Title"]), Paragraph(title, st["Heading3"]), Spacer(1, 4), t, Spacer(1, 6),
               Paragraph("Data shown with its source and effective date. For information only; not an instruction to transact. Past performance does not indicate future returns.", sm)])
    return buf.getvalue()
