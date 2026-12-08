from decimal import Decimal
from datetime import date
from core.services import get_config
from .models import HoldingSnapshot, Folio


def client_portfolio(client):
    """Current holdings = latest snapshot per folio+scheme, valued at the latest NAV on record."""
    stale_days = (get_config("portfolio.settings", {}) or {}).get("nav_stale_days", 5)
    latest = {}
    for s in HoldingSnapshot.objects.filter(folio__client=client).select_related("folio__amc", "scheme__amc").order_by("as_of", "id"):
        latest[(s.folio_id, s.scheme_id)] = s
    rows, total_val, total_inv = [], Decimal(0), Decimal(0)
    alloc = {}
    for s in latest.values():
        if s.units == 0: continue
        navp = s.scheme.nav_point
        nav = navp.value_num if navp else None
        val = (s.units * nav).quantize(Decimal("0.01")) if nav is not None else None
        gain = (val - s.invested_amount) if val is not None and s.invested_amount else None
        stale = bool(navp and (date.today() - navp.effective_date).days > stale_days)
        rows.append({"folio": s.folio, "scheme": s.scheme, "asset_class": s.scheme.asset_class, "risk_level": s.scheme.risk_level,
                     "units": s.units, "invested": s.invested_amount, "nav": nav, "nav_date": navp.effective_date if navp else None,
                     "nav_source": navp.source if navp else "", "value": val, "gain": gain,
                     "gain_pct": round(float(gain / s.invested_amount * 100), 2) if gain is not None and s.invested_amount else None,
                     "stale": stale, "as_of": s.as_of})
        if val is not None:
            total_val += val; alloc[s.scheme.asset_class] = alloc.get(s.scheme.asset_class, Decimal(0)) + val
        total_inv += s.invested_amount
    for r in rows: r["weight"] = round(float(r["value"] / total_val * 100), 1) if r["value"] is not None and total_val else None
    return {"rows": rows, "total_value": total_val, "total_invested": total_inv,
            "total_gain": total_val - total_inv if total_inv else None,
            "allocation": {k: round(float(v / total_val * 100), 1) for k, v in alloc.items()} if total_val else {},
            "missing_nav": sum(1 for r in rows if r["value"] is None), "stale": any(r["stale"] for r in rows)}
