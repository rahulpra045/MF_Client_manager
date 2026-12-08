from django.conf import settings
from django.db import models
from core.models import ImmutableError
from core.services import get_config

RISK_LEVELS = ["Low", "Low to Moderate", "Moderate", "Moderately High", "High", "Very High"]
DATA_FIELDS = ["nav", "expense_ratio", "aum_cr", "fund_manager", "return_1y", "return_3y", "return_5y",
               "return_since_inception", "exit_load", "min_investment", "portfolio_turnover",
               "top_holdings", "sector_allocation", "portfolio_composition"]
DEFAULT_ASSET_CLASS_MAP = {"rules": [
    {"match": "liquid", "asset_class": "Debt"}, {"match": "overnight", "asset_class": "Debt"},
    {"match": "debt", "asset_class": "Debt"}, {"match": "gilt", "asset_class": "Debt"},
    {"match": "bond", "asset_class": "Debt"}, {"match": "income", "asset_class": "Debt"},
    {"match": "duration", "asset_class": "Debt"}, {"match": "money market", "asset_class": "Debt"},
    {"match": "hybrid", "asset_class": "Hybrid"}, {"match": "balanced", "asset_class": "Hybrid"},
    {"match": "arbitrage", "asset_class": "Hybrid"}, {"match": "gold", "asset_class": "Commodity"},
    {"match": "silver", "asset_class": "Commodity"}, {"match": "equity", "asset_class": "Equity"},
    {"match": "cap", "asset_class": "Equity"}, {"match": "elss", "asset_class": "Equity"},
    {"match": "index", "asset_class": "Equity"}, {"match": "sectoral", "asset_class": "Equity"},
    {"match": "thematic", "asset_class": "Equity"}], "default": "Other"}


class AMC(models.Model):
    name = models.CharField(max_length=150, unique=True)
    short_name = models.CharField(max_length=40, blank=True)
    active = models.BooleanField(default=True)
    class Meta:
        verbose_name = "AMC"
        ordering = ["name"]
    def __str__(self): return self.name


class Scheme(models.Model):
    amc = models.ForeignKey(AMC, on_delete=models.PROTECT, related_name="schemes")
    name = models.CharField(max_length=250)
    amfi_code = models.CharField(max_length=20, blank=True, db_index=True)
    isin = models.CharField(max_length=15, blank=True, db_index=True)
    category = models.CharField(max_length=120, blank=True)       # e.g. "Equity Scheme - Large Cap Fund"
    plan = models.CharField(max_length=20, default="Regular")
    option = models.CharField(max_length=30, default="Growth")
    risk_level = models.CharField(max_length=20, blank=True)       # SEBI risk-o-meter
    # --- firm fund-master fields (imported from the firm's fund master sheet)
    category_short = models.CharField(max_length=80, blank=True)   # e.g. "Large Cap"
    firm_class = models.CharField(max_length=30, blank=True)       # firm asset class: Equity / Debt / Hybrid ...
    firm_risk_level = models.CharField(max_length=40, blank=True)  # the firm's own risk grading of the fund
    horizon_years = models.DecimalField(max_digits=5, decimal_places=1, null=True, blank=True)
    age_suitability = models.CharField(max_length=60, blank=True)
    amc_weightage = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    category_weightage = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    fund_weightage = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    eligible = models.BooleanField("On the firm's eligible list", default=True)
    benchmark = models.CharField(max_length=200, blank=True)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["amfi_code"], condition=~models.Q(amfi_code=""), name="uniq_amfi_code")]

    def __str__(self): return self.name

    @property
    def asset_class(self):
        if self.firm_class: return self.firm_class
        cfg = get_config("schemes.asset_class_map", DEFAULT_ASSET_CLASS_MAP)
        c = self.category.lower()
        for r in cfg["rules"]:
            if r["match"].lower() in c:
                return r["asset_class"]
        return cfg.get("default", "Other")

    def latest(self, field, on=None):
        qs = self.datapoints.filter(field=field)
        if on: qs = qs.filter(effective_date__lte=on)
        return qs.order_by("-effective_date", "-id").first()

    @property
    def nav_point(self): return self.latest("nav")


class SchemeDataPoint(models.Model):
    """Append-only. Every value carries its source and effective date (blueprint section 4)."""
    scheme = models.ForeignKey(Scheme, on_delete=models.PROTECT, related_name="datapoints")
    field = models.CharField(max_length=40, db_index=True)
    value_num = models.DecimalField(max_digits=20, decimal_places=6, null=True, blank=True)
    value_text = models.CharField(max_length=300, blank=True)
    effective_date = models.DateField(db_index=True)
    source = models.CharField(max_length=200)
    batch = models.ForeignKey("imports.ImportBatch", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["scheme", "field", "-effective_date"])]
        ordering = ["-effective_date", "-id"]

    @property
    def value(self): return self.value_num if self.value_num is not None else self.value_text

    def save(self, *a, **kw):
        if self.pk and not self._state.adding: raise ImmutableError("Scheme data points are append-only.")
        super().save(*a, **kw)
    def delete(self, *a, **kw): raise ImmutableError("Scheme data points cannot be deleted.")


class SavedComparison(models.Model):
    """Immutable snapshot of a comparison: values, sources and dates exactly as shown at the time."""
    client = models.ForeignKey("clients.Client", null=True, blank=True, on_delete=models.PROTECT, related_name="comparisons")
    title = models.CharField(max_length=200)
    scheme_names = models.JSONField(default=list)
    snapshot = models.JSONField(default=dict)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta: ordering = ["-created_at"]
    def save(self, *a, **kw):
        if self.pk and not self._state.adding: raise ImmutableError("Saved comparisons are immutable.")
        super().save(*a, **kw)
    def delete(self, *a, **kw): raise ImmutableError("Saved comparisons cannot be deleted.")
