from django.contrib import admin
from .models import UnsuitabilityCase, UnsuitabilityLetter, UnsuitabilityAcknowledgement


class RO(admin.ModelAdmin):
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False
    def _scope(self, request, qs, path):
        return qs if request.user.is_superuser or request.user.sees_all_clients else qs.filter(**{path: request.user})


@admin.register(UnsuitabilityCase)
class CaseAdmin(RO):
    list_display = ("case_number", "client", "risk_category", "status", "next_follow_up", "opened_at"); list_filter = ("status", "risk_category")
    search_fields = ("case_number", "client__name", "client__client_code")
    def get_queryset(self, r): return self._scope(r, super().get_queryset(r), "client__relationship_manager")


@admin.register(UnsuitabilityLetter)
class LetterAdmin(RO):
    list_display = ("reference", "case", "version", "generated_at", "sent_at", "sent_via")
    def get_queryset(self, r): return self._scope(r, super().get_queryset(r), "case__client__relationship_manager")


@admin.register(UnsuitabilityAcknowledgement)
class AckAdmin(RO):
    list_display = ("case", "letter", "response", "method", "received_on", "recorded_by")
    def get_queryset(self, r): return self._scope(r, super().get_queryset(r), "case__client__relationship_manager")
