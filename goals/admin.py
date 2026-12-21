from django import forms
from django.contrib import admin
from .models import FinancialGoal, FinancialStrength, goal_types


def _scoped(request, qs):
    return qs if request.user.is_superuser or request.user.sees_all_clients else qs.filter(client__relationship_manager=request.user)


class GoalForm(forms.ModelForm):
    class Meta:
        model = FinancialGoal
        fields = "__all__"
    def clean_goal_type(self):
        t = self.cleaned_data["goal_type"]
        if t not in goal_types(): raise forms.ValidationError(f"Allowed goal types: {', '.join(goal_types())}")
        return t


@admin.register(FinancialGoal)
class GoalAdmin(admin.ModelAdmin):
    form = GoalForm
    list_display = ("client", "name", "goal_type", "target_amount", "target_date", "priority", "progress_pct", "status")
    list_filter = ("goal_type", "status", "priority")
    search_fields = ("name", "client__name", "client__client_code")
    def get_queryset(self, r): return _scoped(r, super().get_queryset(r))
    def save_model(self, request, obj, form, change): obj.save(_user=request.user)
    def has_delete_permission(self, request, obj=None): return False


@admin.register(FinancialStrength)
class StrengthAdmin(admin.ModelAdmin):
    list_display = ("client", "version", "result", "savings_rate_pct", "emi_ratio_pct", "emergency_months_disp", "assessed_at")
    readonly_fields = ("version", "assessed_by", "assessed_at", "result", "savings_rate_pct", "emi_ratio_pct", "emergency_months_disp")
    @admin.display(description="Result")
    def result(self, o): return o.bucket if o.pk else "-"
    @admin.display(description="Savings rate") 
    def savings_rate_pct(self, o): return f"{o.savings_rate:.0%}" if o.pk else "-"
    @admin.display(description="EMI / income")
    def emi_ratio_pct(self, o): return f"{o.emi_ratio:.0%}" if o.pk else "-"
    @admin.display(description="Emergency months")
    def emergency_months_disp(self, o): return f"{o.emergency_months:.1f}" if o.pk else "-"
    def get_queryset(self, r): return _scoped(r, super().get_queryset(r))
    def has_change_permission(self, request, obj=None): return obj is None   # add-only; history immutable
    def has_delete_permission(self, request, obj=None): return False
    def save_model(self, request, obj, form, change):
        obj.assessed_by = request.user
        obj.save(_user=request.user)
