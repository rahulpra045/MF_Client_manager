from django.contrib import admin
from .models import AMC, Scheme, SchemeDataPoint, DATA_FIELDS


@admin.register(AMC)
class AMCAdmin(admin.ModelAdmin):
    list_display = ("name", "short_name", "active"); search_fields = ("name",)
    def has_delete_permission(self, request, obj=None): return False


@admin.register(Scheme)
class SchemeAdmin(admin.ModelAdmin):
    list_display = ("name", "amc", "firm_class", "category_short", "risk_level", "firm_risk_level", "horizon_years", "eligible", "active")
    list_filter = ("amc", "firm_class", "risk_level", "eligible", "plan", "active"); search_fields = ("name", "amfi_code", "isin")
    readonly_fields = ("latest_data",)
    def has_delete_permission(self, request, obj=None): return False

    @admin.display(description="Latest recorded data (value, date, source)")
    def latest_data(self, obj):
        from django.utils.html import format_html, format_html_join
        if not obj or not obj.pk: return "-"
        rows = []
        for f in DATA_FIELDS:
            p = obj.latest(f)
            if p: rows.append((f.replace("_", " "), p.value, p.effective_date, p.source))
        if not rows: return "No data imported yet."
        return format_html("<table>{}</table>", format_html_join("", "<tr><td>{}</td><td><b>{}</b></td><td>{}</td><td>{}</td></tr>", rows))


@admin.register(SchemeDataPoint)
class PointAdmin(admin.ModelAdmin):
    list_display = ("scheme", "field", "value_num", "value_text", "effective_date", "source")
    list_filter = ("field",); search_fields = ("scheme__name", "scheme__amfi_code", "source")
    def has_add_permission(self, request): return request.user.is_superuser or request.user.has_perm("schemes.add_schemedatapoint")
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False
