from django.contrib import admin
from .models import Proposal, ProposalVersion, ProposalResponse


class RO(admin.ModelAdmin):
    def has_add_permission(self, r): return False
    def has_change_permission(self, r, obj=None): return False
    def has_delete_permission(self, r, obj=None): return False
    def scoped(self, r, qs, path): return qs if r.user.is_superuser or r.user.sees_all_clients else qs.filter(**{path: r.user})


@admin.register(Proposal)
class PA(RO):
    list_display = ("number", "client", "title", "status", "created_at"); list_filter = ("status",); search_fields = ("number", "client__name", "title")
    def get_queryset(self, r): return self.scoped(r, super().get_queryset(r), "client__relationship_manager")


@admin.register(ProposalVersion)
class PVA(RO):
    list_display = ("proposal", "version", "status", "issued_at", "valid_until", "sent_at")
    def get_queryset(self, r): return self.scoped(r, super().get_queryset(r), "proposal__client__relationship_manager")


@admin.register(ProposalResponse)
class PRA(RO):
    list_display = ("proposal", "version", "response", "method", "received_on", "recorded_by")
    def get_queryset(self, r): return self.scoped(r, super().get_queryset(r), "proposal__client__relationship_manager")
