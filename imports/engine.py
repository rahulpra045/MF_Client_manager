"""Controlled import: parse -> validate (dry run, nothing saved) -> commit (explicit second step).
Column names are matched through admin-configurable aliases (config key imports.mappings)."""
import csv, hashlib, io, re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from core.services import get_config, audit, add_timeline
from .models import ImportBatch

DEFAULT_MAPPINGS = {
    "scheme_master": {"amfi_code": ["amfi code", "scheme code", "amfi_code"], "isin": ["isin"],
                      "scheme_name": ["scheme name", "scheme_name", "name"], "amc": ["amc", "fund house", "amc name"],
                      "category": ["category", "scheme category"], "plan": ["plan"], "option": ["option"],
                      "risk_level": ["risk level", "riskometer", "risk-o-meter", "risk"], "benchmark": ["benchmark"]},
    "nav": {"amfi_code": ["amfi code", "scheme code"], "nav": ["nav", "net asset value"], "date": ["date", "nav date"]},
    "scheme_data": {"amfi_code": ["amfi code", "scheme code"], "isin": ["isin"], "field": ["field", "parameter"],
                    "value": ["value"], "effective_date": ["effective date", "as on", "date"], "source": ["source"]},
    "holdings": {"client": ["client", "client code", "client id", "pan"], "folio_number": ["folio", "folio number", "folio no"],
                 "amc": ["amc", "fund house"], "scheme_ref": ["scheme", "scheme name", "amfi code", "scheme code", "isin"],
                 "units": ["units", "balance units", "closing units"], "invested_amount": ["invested amount", "cost", "cost value", "amount invested"],
                 "as_of": ["as of", "as on", "date", "statement date"]},
    "fund_master": {"amc": ["amc", "fund house", "amc name"], "fund": ["fund", "fund name", "scheme", "scheme name"], "class": ["class", "asset class"],
                    "category": ["category"], "category_full": ["category (full name)", "category full name", "full category"],
                    "risk": ["risk", "risk-o-meter", "riskometer", "risk level", "sebi risk"], "firm_risk": ["firm risk level", "firm risk"],
                    "horizon": ["horizon (years)", "horizon", "horizon years"], "age": ["age suitability", "age"], "amc_w": ["amc weightage"],
                    "cat_w": ["category weightage"], "fund_w": ["fund weightage"], "eligible": ["elegibility", "eligibility", "eligible"],
                    "amfi_code": ["amfi code", "scheme code"], "isin": ["isin"]},
    "clients": {"name": ["name", "client name", "full name"], "client_type": ["type", "client type"], "pan": ["pan", "pan number"],
                "dob": ["date of birth", "dob", "birth date"], "email": ["email", "email id"], "mobile": ["mobile", "phone", "mobile number", "contact"],
                "occupation": ["occupation"], "address": ["address"], "rm": ["relationship manager", "rm", "manager"],
                "comm": ["communication preference", "preferred communication"], "consent": ["marketing consent", "newsletter consent", "consent"],
                "legacy": ["client code", "client id", "id", "code"]},
    "review_summary": {"client": ["client", "client code", "client id", "pan"], "financial_year": ["financial year", "fy"],
                       "review_date": ["review date", "date"], "portfolio_value": ["portfolio value", "current value", "market value"],
                       "invested_value": ["invested value", "invested amount", "cost"], "risk_category": ["risk category", "risk profile"],
                       "goals_summary": ["goals", "goal progress", "goals summary"], "recommendations": ["recommendations", "recommendation"],
                       "action_points": ["action points", "actions"]},
}
DATE_FORMATS = ["%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d-%b-%Y", "%d %b %Y", "%d-%b-%y"]


def mappings(kind):
    return (get_config("imports.mappings", {}) or {}).get(kind) or DEFAULT_MAPPINGS[kind]


def _norm(h): return re.sub(r"[\s_\-]+", " ", str(h or "").strip().lower())


def parse_date(v):
    if isinstance(v, datetime): return v.date()
    if isinstance(v, date): return v
    v = str(v or "").strip()
    for f in DATE_FORMATS:
        try: return datetime.strptime(v, f).date()
        except ValueError: pass
    raise ValueError(f"Unreadable date {v!r}")


def parse_dec(v, name):
    try: return Decimal(str(v).replace(",", "").strip())
    except (InvalidOperation, ValueError): raise ValueError(f"{name} is not a number: {v!r}")


def read_table(file, filename):
    """Returns list of raw dict rows keyed by normalised header."""
    data = file.read()
    if filename.lower().endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook
        ws = load_workbook(io.BytesIO(data), read_only=True, data_only=True).active
        rows = list(ws.iter_rows(values_only=True))
        if not rows: return data, []
        hdr = [_norm(h) for h in rows[0]]
        return data, [dict(zip(hdr, r)) for r in rows[1:] if any(c not in (None, "") for c in r)]
    text = data.decode("utf-8-sig", errors="replace")
    dialect = csv.Sniffer().sniff(text[:2000], delimiters=",;\t|") if text.strip() else csv.excel
    rd = csv.reader(io.StringIO(text), dialect)
    rows = [r for r in rd if any(c.strip() for c in r)]
    if not rows: return data, []
    hdr = [_norm(h) for h in rows[0]]
    return data, [dict(zip(hdr, r)) for r in rows[1:]]


def pick(row, aliases):
    for a in aliases:
        v = row.get(_norm(a))
        if v not in (None, ""): return v
    return None


def parse_amfi_nav(data):
    """AMFI file: Scheme Code;ISIN Div Payout/ISIN Growth;ISIN Div Reinvestment;Scheme Name;Net Asset Value;Date"""
    rows = []
    for line in data.decode("utf-8-sig", errors="replace").splitlines():
        p = [x.strip() for x in line.split(";")]
        if len(p) >= 6 and p[0].isdigit():
            rows.append({"amfi_code": p[0], "isin": p[1] if p[1] not in ("", "-") else "", "scheme_name": p[3], "nav": p[4], "date": p[5]})
    return rows


# ------------------------------------------------------------------ validation
def validate(kind, file, filename, user, source_label="", effective_date=None, options=None):
    from clients.models import Client
    from schemes.models import Scheme, AMC
    options = options or {}
    data, raw = (file.read(), None) if kind == "amfi_nav" else read_table(file, filename)
    sha = hashlib.sha256(data).hexdigest()
    warnings, errors, good = [], [], []
    if ImportBatch.objects.filter(sha256=sha, kind=kind, status="committed").exists():
        warnings.append("This exact file was already committed earlier. Re-committing is safe (duplicates are skipped) but check you chose the right file.")
    if kind == "amfi_nav":
        rows = [(i + 1, r) for i, r in enumerate(parse_amfi_nav(data))]
        if not rows: errors.append({"row": 0, "message": "No NAV rows recognised. Expected the AMFI NAVAll format (semicolon separated)."})
    else:
        m = mappings(kind)
        rows = [(i + 2, {k: pick(r, al) for k, al in m.items()}) for i, r in enumerate(raw)]
        if raw:
            missing = [k for k, al in m.items() if all(_norm(a) not in raw[0] for a in al)]
            required = {"scheme_master": ["scheme_name", "amc"], "nav": ["amfi_code", "nav", "date"],
                        "scheme_data": ["field", "value"], "holdings": ["client", "folio_number", "amc", "scheme_ref", "units", "as_of"],
                        "review_summary": ["client", "financial_year", "review_date"], "fund_master": ["amc", "fund"], "clients": ["name"]}[kind]
            for k in missing:
                if k in required: errors.append({"row": 1, "message": f"Required column for '{k}' not found. Accepted headers: {', '.join(m[k])}"})
        else:
            errors.append({"row": 0, "message": "File has no data rows."})
    if not any(e["row"] == 1 for e in errors):
        seen = set()
        for rn, r in rows:
            try:
                clean = _validate_row(kind, r, user, effective_date, source_label, options, seen)
                good.append(clean)
            except ValueError as e:
                errors.append({"row": rn, "message": str(e)})
    if kind == "clients" and good:
        n = {a: sum(1 for g in good if g["action"] == a) for a in ("create", "update", "skip")}
        warnings.append(f"{n['create']} new client(s); {n['update']} existing to be updated; {n['skip']} already exist and will be skipped" + ("" if options.get("update_existing") else " (tick 'update existing' to change them)"))
    b = ImportBatch.objects.create(kind=kind, filename=filename, sha256=sha, source_label=source_label or filename,
                                   effective_date=effective_date, total_rows=len(rows), valid_rows=len(good),
                                   error_rows=len({e["row"] for e in errors if e["row"] > 1}), warnings=warnings, errors=errors[:500],
                                   parsed=good, options=options, uploaded_by=user)
    audit(user, "import_validated", b, after={"kind": kind, "rows": len(rows), "errors": len(errors)})
    return b


def _find_scheme(ref):
    from schemes.models import Scheme
    ref = str(ref).strip()
    s = Scheme.objects.filter(amfi_code=ref).first() or Scheme.objects.filter(isin__iexact=ref).first()
    if not s:
        named = list(Scheme.objects.filter(name__iexact=ref)[:2])
        if len(named) > 1: raise ValueError(f"More than one scheme is called {ref!r}; use the AMFI code or ISIN instead.")
        s = named[0] if named else None
    if not s: raise ValueError(f"Scheme not found: {ref!r} (import the scheme master first)")
    return s


ASSET_CLASSES = {"equity": "Equity", "debt": "Debt", "hybrid": "Hybrid", "gold": "Commodity", "commodity": "Commodity", "other": "Other"}
CLIENT_TYPES = {"individual": "individual", "minor": "minor", "huf": "huf", "company": "company", "trust": "trust", "llp": "llp", "partnership": "partnership"}
PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")


def parse_yes_no(v, what):
    t = str(v or "").strip().lower()
    if t == "": return None
    if t in ("yes", "y", "true", "1", "eligible", "ok"): return True
    if t in ("no", "n", "false", "0", "not eligible", "ineligible", "not-eligible"): return False
    raise ValueError(f"{what} must be Yes or No, not {v!r}")


def _opt_dec(v, name, lo=0, hi=None):
    if v in (None, ""): return ""
    d = parse_dec(v, name)
    if d < lo or (hi is not None and d > hi): raise ValueError(f"{name} {d} is out of range")
    return str(d)


def _fund_master_row(r, seen):
    from schemes.models import RISK_LEVELS, Scheme
    amc, fund = str(r["amc"] or "").strip(), str(r["fund"] or "").strip()
    if not amc or not fund: raise ValueError("AMC and Fund are both required")
    risk = str(r["risk"] or "").strip()
    risk_n = next((x for x in RISK_LEVELS if x.lower() == re.sub(r"[\s\-]+", " ", risk.lower())), "") if risk else ""
    if risk and not risk_n: raise ValueError(f"Unknown Risk {risk!r}. Allowed: {', '.join(RISK_LEVELS)}")
    cls = str(r["class"] or "").strip()
    cls = ASSET_CLASSES.get(cls.lower(), cls.title()) if cls else ""
    key = (amc.lower(), fund.lower())
    if key in seen: raise ValueError(f"Duplicate fund in file: {amc} / {fund}")
    seen.add(key)
    code, isin = str(r["amfi_code"] or "").strip(), str(r["isin"] or "").strip()
    n = Scheme.objects.filter(amc__name__iexact=amc, name__iexact=fund).count()
    if n > 1: raise ValueError(f"{fund} appears more than once under {amc} in the database; fix it in the Scheme master first")
    return {"amc": amc, "fund": fund, "cls": cls, "category": str(r["category"] or "").strip(), "category_full": str(r["category_full"] or "").strip(),
            "risk": risk_n, "firm_risk": str(r["firm_risk"] or "").strip(), "horizon": _opt_dec(r["horizon"], "Horizon (Years)", 0, 60),
            "age": str(r["age"] or "").strip(), "amc_w": _opt_dec(r["amc_w"], "AMC Weightage"), "cat_w": _opt_dec(r["cat_w"], "Category Weightage"),
            "fund_w": _opt_dec(r["fund_w"], "Fund Weightage"), "eligible": parse_yes_no(r["eligible"], "Eligibility"), "amfi_code": code, "isin": isin}


def _client_row(r, user, seen, options):
    from django.contrib.auth import get_user_model
    from django.core.validators import validate_email
    from django.core.exceptions import ValidationError
    from clients.models import Client
    name = str(r["name"] or "").strip()
    if not name: raise ValueError("Name is required")
    pan = str(r["pan"] or "").strip().upper()
    if pan and not PAN_RE.match(pan): raise ValueError(f"PAN {pan!r} must look like ABCDE1234F")
    email = str(r["email"] or "").strip()
    if email:
        try: validate_email(email)
        except ValidationError: raise ValueError(f"Email {email!r} is not valid")
    mobile = re.sub(r"\.0$", "", str(r["mobile"] or "").strip())
    if mobile and not re.match(r"^[0-9+ \-]{8,15}$", mobile): raise ValueError(f"Mobile {mobile!r} is not valid")
    dob = ""
    if r["dob"] not in (None, ""):
        d = parse_date(r["dob"])
        if d >= date.today(): raise ValueError("Date of birth must be in the past")
        dob = d.isoformat()
    ct = str(r["client_type"] or "individual").strip().lower()
    if ct not in CLIENT_TYPES: raise ValueError(f"Unknown type {ct!r}. Allowed: {', '.join(CLIENT_TYPES)}")
    consent = parse_yes_no(r["consent"], "Marketing consent")
    legacy = str(r["legacy"] or "").strip()
    rm_id = None; rm_txt = str(r["rm"] or "").strip()
    own_only = bool(user.role and user.role.client_scope == "own" and not user.is_superuser)
    if rm_txt:
        U = get_user_model()
        matches = [u for u in U.objects.filter(is_active=True) if rm_txt.lower() in (u.username.lower(), (u.get_full_name() or "").lower())]
        if not matches: raise ValueError(f"Relationship manager {rm_txt!r} not found (use the login name or full name)")
        if len(matches) > 1: raise ValueError(f"Relationship manager {rm_txt!r} matches more than one user")
        rm_id = matches[0].pk
        if own_only and rm_id != user.pk: raise ValueError("You can only import clients assigned to yourself")
    elif own_only: rm_id = user.pk
    existing = None
    if pan: existing = Client.objects.filter(pan=pan).first()
    if existing is None and legacy: existing = Client.objects.filter(custom_fields__legacy_code=legacy).first()
    if existing is not None and not Client.objects.for_user(user).filter(pk=existing.pk).exists(): raise ValueError("This client already exists and belongs to another manager")
    key = pan or legacy or f"{name.lower()}|{mobile}"
    if key in seen: raise ValueError("Duplicate client row in file")
    seen.add(key)
    action = "create" if existing is None else ("update" if options.get("update_existing") else "skip")
    return {"name": name, "client_type": ct, "pan": pan, "dob": dob, "email": email, "mobile": mobile, "occupation": str(r["occupation"] or "").strip(),
            "address": str(r["address"] or "").strip(), "rm_id": rm_id, "comm": str(r["comm"] or "").strip(), "consent": consent, "legacy": legacy,
            "existing_id": existing.pk if existing else None, "action": action}


def _validate_row(kind, r, user, default_date, source, options, seen):
    from clients.models import Client
    today = date.today()
    if kind == "fund_master": return _fund_master_row(r, seen)
    if kind == "clients": return _client_row(r, user, seen, options)
    if kind == "scheme_master":
        if not r["scheme_name"] or not r["amc"]: raise ValueError("Scheme name and AMC are required")
        if not (r["amfi_code"] or r["isin"]): raise ValueError("AMFI code or ISIN is required to identify the scheme")
        rl = (r["risk_level"] or "").strip()
        from schemes.models import RISK_LEVELS
        if rl and rl.lower() not in [x.lower() for x in RISK_LEVELS]: raise ValueError(f"Unknown risk level {rl!r}. Allowed: {', '.join(RISK_LEVELS)}")
        key = str(r["amfi_code"] or r["isin"])
        if key in seen: raise ValueError(f"Duplicate scheme in file: {key}")
        seen.add(key)
        return {k: ("" if v is None else str(v).strip()) for k, v in r.items()} | {"risk_level": next((x for x in RISK_LEVELS if x.lower() == rl.lower()), "")}
    if kind in ("nav", "amfi_nav"):
        d = parse_date(r["date"]); n = parse_dec(r["nav"], "NAV")
        if d > today: raise ValueError("NAV date is in the future")
        if n <= 0: raise ValueError("NAV must be positive")
        key = (str(r["amfi_code"]), d)
        if key in seen: raise ValueError(f"Duplicate NAV row for {key[0]} on {d}")
        seen.add(key)
        return {"amfi_code": str(r["amfi_code"]).strip(), "isin": r.get("isin", ""), "scheme_name": r.get("scheme_name", ""), "nav": str(n), "date": d.isoformat()}
    if kind == "scheme_data":
        from schemes.models import DATA_FIELDS
        f = str(r["field"]).strip().lower()
        if f not in DATA_FIELDS: raise ValueError(f"Unknown field {f!r}. Allowed: {', '.join(DATA_FIELDS)}")
        ref = r["amfi_code"] or r["isin"]
        if not ref: raise ValueError("AMFI code or ISIN required")
        _find_scheme(ref)
        d = parse_date(r["effective_date"] or default_date) if (r["effective_date"] or default_date) else None
        if d is None: raise ValueError("Effective date required (in file or on the upload form)")
        src = (r["source"] or source or "").strip()
        if not src: raise ValueError("Source is required for every scheme data value")
        return {"ref": str(ref), "field": f, "value": str(r["value"]).strip(), "effective_date": d.isoformat(), "source": src}
    if kind == "review_summary":
        from reviews.models import check_fy
        ident = str(r["client"]).strip()
        c = Client.objects.for_user(user).filter(client_code=ident).first() or Client.objects.for_user(user).filter(pan__iexact=ident).first()
        if not c: raise ValueError(f"Client not found or not in your access: {ident!r}")
        fy = check_fy(r["financial_year"]); d = parse_date(r["review_date"])
        if d > today: raise ValueError("Review date is in the future")
        pv = str(parse_dec(r["portfolio_value"], "Portfolio value")) if r["portfolio_value"] not in (None, "") else ""
        iv = str(parse_dec(r["invested_value"], "Invested value")) if r["invested_value"] not in (None, "") else ""
        if not (pv or r["recommendations"] or r["goals_summary"]): raise ValueError("Row has no review content (value, goals or recommendations)")
        key = (c.pk, fy, d.isoformat(), pv)
        if key in seen: raise ValueError("Duplicate review row in file")
        seen.add(key)
        return {"client_id": c.pk, "fy": fy, "review_date": d.isoformat(), "portfolio_value": pv, "invested_value": iv,
                "risk_category": str(r["risk_category"] or "").strip(), "goals_summary": str(r["goals_summary"] or "").strip(),
                "recommendations": str(r["recommendations"] or "").strip(),
                "action_points": [x.strip() for x in re.split(r"[;\n]", str(r["action_points"] or "")) if x.strip()]}
    if kind == "holdings":
        ident = str(r["client"]).strip()
        c = Client.objects.for_user(user).filter(client_code=ident).first() or Client.objects.for_user(user).filter(pan__iexact=ident).first()
        if not c: raise ValueError(f"Client not found or not in your access: {ident!r}")
        _find_scheme(r["scheme_ref"])
        units = parse_dec(r["units"], "Units")
        if units < 0: raise ValueError("Units cannot be negative")
        inv = parse_dec(r["invested_amount"], "Invested amount") if r["invested_amount"] not in (None, "") else Decimal(0)
        d = parse_date(r["as_of"] or default_date) if (r["as_of"] or default_date) else None
        if d is None or d > today: raise ValueError("As-of date missing or in the future")
        from schemes.models import AMC
        if not AMC.objects.filter(name__iexact=str(r["amc"]).strip()).exists(): raise ValueError(f"AMC not found: {r['amc']!r}")
        key = (c.pk, str(r["folio_number"]).strip(), str(r["scheme_ref"]).strip().lower(), d)
        if key in seen: raise ValueError("Duplicate holding row in file")
        seen.add(key)
        return {"client_id": c.pk, "folio_number": str(r["folio_number"]).strip(), "amc": str(r["amc"]).strip(),
                "scheme_ref": str(r["scheme_ref"]).strip(), "units": str(units), "invested_amount": str(inv), "as_of": d.isoformat()}


# ------------------------------------------------------------------ commit
@transaction.atomic
def commit(batch, user, skip_invalid=False):
    from clients.models import Client
    from schemes.models import AMC, Scheme, SchemeDataPoint
    from portfolio.models import Folio, HoldingSnapshot
    if batch.status != "validated": raise ValueError("Only a validated batch can be committed.")
    if batch.errors and not skip_invalid: raise ValueError("Batch has errors. Fix the file, or choose 'skip invalid rows'.")
    if not batch.parsed: raise ValueError("Nothing valid to commit.")
    created = skipped = 0
    touched = {}
    for r in batch.parsed:
        if batch.kind == "scheme_master":
            amc, _ = AMC.objects.get_or_create(name=r["amc"])
            s = (Scheme.objects.filter(amfi_code=r["amfi_code"]).first() if r["amfi_code"] else None) or (Scheme.objects.filter(isin=r["isin"]).first() if r["isin"] else None)
            vals = dict(amc=amc, name=r["scheme_name"], amfi_code=r["amfi_code"], isin=r["isin"], category=r["category"],
                        plan=r["plan"] or "Regular", option=r["option"] or "Growth", risk_level=r["risk_level"], benchmark=r["benchmark"])
            if s:
                for k, v in vals.items(): setattr(s, k, v)
                s.save()
            else: Scheme.objects.create(**vals)
            created += 1
        elif batch.kind in ("nav", "amfi_nav"):
            s = Scheme.objects.filter(amfi_code=r["amfi_code"]).first()
            if not s and batch.options.get("create_missing") and r.get("scheme_name"):
                amc, _ = AMC.objects.get_or_create(name=batch.options.get("default_amc") or "Unassigned AMC")
                s = Scheme.objects.create(amc=amc, name=r["scheme_name"], amfi_code=r["amfi_code"], isin=r.get("isin", ""))
            if not s: skipped += 1; continue
            if SchemeDataPoint.objects.filter(scheme=s, field="nav", effective_date=r["date"], source=batch.source_label).exists(): skipped += 1; continue
            SchemeDataPoint.objects.create(scheme=s, field="nav", value_num=r["nav"], effective_date=r["date"], source=batch.source_label, batch=batch)
            created += 1
        elif batch.kind == "scheme_data":
            s = _find_scheme(r["ref"])
            num = None
            try: num = Decimal(r["value"].replace(",", "").replace("%", ""))
            except (InvalidOperation, ValueError): pass
            if SchemeDataPoint.objects.filter(scheme=s, field=r["field"], effective_date=r["effective_date"], source=r["source"]).exists(): skipped += 1; continue
            SchemeDataPoint.objects.create(scheme=s, field=r["field"], value_num=num, value_text="" if num is not None else r["value"],
                                           effective_date=r["effective_date"], source=r["source"], batch=batch)
            created += 1
        elif batch.kind == "fund_master":
            amc = AMC.objects.filter(name__iexact=r["amc"]).first() or AMC.objects.create(name=r["amc"])
            sch = (Scheme.objects.filter(amfi_code=r["amfi_code"]).first() if r["amfi_code"] else None) or (Scheme.objects.filter(isin__iexact=r["isin"]).first() if r["isin"] else None) \
                or Scheme.objects.filter(amc=amc, name__iexact=r["fund"]).first()
            new = sch is None
            if new:
                low = r["fund"].lower()
                sch = Scheme(amc=amc, name=r["fund"], plan="Direct" if "direct" in low else "Regular", option="IDCW" if ("idcw" in low or "dividend" in low) else "Growth")
            sch.amc = amc
            if r["category_full"] or r["category"]: sch.category = r["category_full"] or r["category"]
            for f, k in (("category_short", "category"), ("firm_class", "cls"), ("firm_risk_level", "firm_risk"), ("age_suitability", "age"), ("amfi_code", "amfi_code"), ("isin", "isin")):
                if r[k]: setattr(sch, f, r[k])
            if r["risk"]: sch.risk_level = r["risk"]
            for f, k in (("horizon_years", "horizon"), ("amc_weightage", "amc_w"), ("category_weightage", "cat_w"), ("fund_weightage", "fund_w")):
                if r[k] != "": setattr(sch, f, Decimal(r[k]))
            if r["eligible"] is not None: sch.eligible = r["eligible"]
            sch.save(); created += 1
        elif batch.kind == "clients":
            if r["action"] == "skip": skipped += 1; continue
            from onboarding.models import generate_checklist
            c = Client.objects.get(pk=r["existing_id"]) if r["action"] == "update" else Client()
            c.name = r["name"]; c.client_type = r["client_type"]
            for f in ("pan", "email", "mobile", "occupation", "address"):
                if r[f]: setattr(c, f, r[f])
            if r["comm"]: c.communication_preference = r["comm"]
            if r["dob"]: c.date_of_birth = date.fromisoformat(r["dob"])
            if r["rm_id"]: c.relationship_manager_id = r["rm_id"]
            if r["consent"] is not None:
                if r["consent"] and not c.marketing_consent: c.marketing_consent_on = date.today()
                c.marketing_consent = r["consent"]
            if r["legacy"]: c.custom_fields = {**(c.custom_fields or {}), "legacy_code": r["legacy"]}
            c.save(_user=user)
            if r["action"] == "create": generate_checklist(c, user)
            created += 1
        elif batch.kind == "review_summary":
            from reviews.models import add_review, ReviewRecord
            c = Client.objects.get(pk=r["client_id"])
            if ReviewRecord.objects.filter(client=c, financial_year=r["fy"], review_date=r["review_date"],
                                           portfolio_value=(r["portfolio_value"] or None), batch__isnull=False).exists(): skipped += 1; continue
            add_review(c, user, r["fy"], date.fromisoformat(r["review_date"]), source=batch.source_label, batch=batch,
                       portfolio_value=Decimal(r["portfolio_value"]) if r["portfolio_value"] else None,
                       invested_value=Decimal(r["invested_value"]) if r["invested_value"] else None,
                       risk_category=r["risk_category"], goals_summary=r["goals_summary"], recommendations=r["recommendations"],
                       action_points=r["action_points"]); created += 1
        elif batch.kind == "holdings":
            c = Client.objects.get(pk=r["client_id"])
            amc = AMC.objects.get(name__iexact=r["amc"])
            folio, _ = Folio.objects.get_or_create(amc=amc, folio_number=r["folio_number"], defaults={"client": c})
            if folio.client_id != c.pk: skipped += 1; continue          # folio already belongs to another client: never reassigned silently
            s = _find_scheme(r["scheme_ref"])
            if HoldingSnapshot.objects.filter(folio=folio, scheme=s, as_of=r["as_of"]).exists(): skipped += 1; continue
            HoldingSnapshot.objects.create(folio=folio, scheme=s, as_of=r["as_of"], units=r["units"], invested_amount=r["invested_amount"], batch=batch)
            touched.setdefault(c.pk, set()).add(r["as_of"]); created += 1
    for cid, dates in touched.items():
        add_timeline(Client.objects.get(pk=cid), "portfolio_import", f"Portfolio imported as of {max(dates)} (batch {batch.pk})", user=user, batch=batch.pk)
    batch.status, batch.committed_at = "committed", timezone.now()
    batch.result_summary = {"created": created, "skipped_existing_or_unmatched": skipped}
    batch.parsed = []     # free space; the source facts now live in the target tables
    batch.save()
    audit(user, "import_committed", batch, after=batch.result_summary)
    return batch


# Column headings and an example row for the downloadable Excel templates.
TEMPLATES = {
    "fund_master": (["AMC", "Fund", "Class", "Category", "Category (Full Name)", "Risk", "Firm Risk Level", "Horizon (Years)", "Age Suitability", "AMC Weightage",
                     "Category Weightage", "Fund Weightage", "Elegibility"],
                    ["Sample Mutual Fund", "Sample Large Cap Fund - Regular Growth", "Equity", "Large Cap", "Equity Scheme - Large Cap Fund", "Very High", "Aggressive",
                     7, "18-50", 10, 15, 8, "Yes"]),
    "clients": (["Client Code", "Name", "Type", "PAN", "Date of Birth", "Email", "Mobile", "Occupation", "Address", "Relationship Manager", "Communication Preference", "Marketing Consent"],
                ["OLD-001", "Asha Rao", "individual", "ABCDE1234F", "1985-03-10", "asha@example.com", "9810000000", "Engineer", "Delhi", "priya", "email", "Yes"]),
    "scheme_master": (["AMFI Code", "ISIN", "Scheme Name", "AMC", "Category", "Plan", "Option", "Risk Level", "Benchmark"],
                      ["900001", "INF000A00001", "Sample Large Cap Fund - Regular Growth", "Sample Mutual Fund", "Equity Scheme - Large Cap Fund", "Regular", "Growth", "Very High", "Nifty 100 TRI"]),
    "holdings": (["Client", "Folio", "AMC", "Scheme", "Units", "Invested Amount", "As On"], ["CLIENT-00001", "1234567/89", "Sample Mutual Fund", "900001", 500.25, 60000, "2026-11-13"]),
    "review_summary": (["Client", "Financial Year", "Review Date", "Portfolio Value", "Invested Value", "Risk Category", "Goals", "Recommendations", "Action Points"],
                       ["CLIENT-00001", "2025-26", "2026-05-10", 138000, 120000, "Moderate", "Retirement 25% funded", "Increase SIP", "Update nominee"]),
}
