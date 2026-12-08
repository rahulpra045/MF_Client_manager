from django.contrib import admin
from .models import Folio, HoldingSnapshot, GoalMapping


def scoped(request, qs, path):
    return qs if request.user.is_superuser or request.user.sees_all_clients else qs.filter(**{path: request.user})


@admin.register(Folio)
class FolioAdmin(admin.ModelAdmin):
    list_display = ("folio_number", "amc", "client", "holding_mode", "status"); search_fields = ("folio_number", "client__name", "client__client_code")
    list_filter = ("amc", "status")
    def get_queryset(self, r): return scoped(r, super().get_queryset(r), "client__relationship_manager")
    def has_delete_permission(self, request, obj=None): return False


@admin.register(HoldingSnapshot)
class SnapshotAdmin(admin.ModelAdmin):
    list_display = ("folio", "scheme", "as_of", "units", "invested_amount"); list_filter = ("as_of",)
    search_fields = ("folio__folio_number", "scheme__name", "folio__client__name")
    def get_queryset(self, r): return scoped(r, super().get_queryset(r), "folio__client__relationship_manager")
    def has_add_permission(self, request): return False         # holdings arrive only through validated imports
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False


@admin.register(GoalMapping)
class MappingAdmin(admin.ModelAdmin):
    list_display = ("goal", "folio", "scheme", "allocation_pct")
    def get_queryset(self, r): return scoped(r, super().get_queryset(r), "goal__client__relationship_manager")
    def save_model(self, request, obj, form, change): obj.save(_user=request.user)
