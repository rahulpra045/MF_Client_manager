from django.contrib import admin
from .models import AgreementIssue, AgreementResponse


class RO(admin.ModelAdmin):
    def has_add_permission(self, r): return False
    def has_change_permission(self, r, obj=None): return False
    def has_delete_permission(self, r, obj=None): return False


@admin.register(AgreementIssue)
class AIA(RO):
    list_display = ("reference", "client", "title", "version", "status", "sent_at")
    def get_queryset(self, r):
        qs = super().get_queryset(r); return qs if r.user.is_superuser or r.user.sees_all_clients else qs.filter(client__relationship_manager=r.user)


@admin.register(AgreementResponse)
class ARA(RO):
    list_display = ("agreement", "response", "method", "received_on", "recorded_by")
