from django.contrib import admin
from .models import RiskAssessment


@admin.register(RiskAssessment)
class RiskAssessmentAdmin(admin.ModelAdmin):
    list_display = ("client", "version", "category", "total_score", "mode", "assessed_at", "reassess_due")
    list_filter = ("category", "mode")
    search_fields = ("client__name", "client__client_code")
    readonly_fields = [f.name for f in RiskAssessment._meta.fields]
    def has_add_permission(self, request): return False          # assessments are run from the client's risk page
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False
    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs if request.user.is_superuser or request.user.sees_all_clients else qs.filter(client__relationship_manager=request.user)
