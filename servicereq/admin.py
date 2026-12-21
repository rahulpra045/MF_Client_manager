from django.contrib import admin
from .models import ServiceRequest, Complaint


class RO(admin.ModelAdmin):
    def has_add_permission(self, r): return False
    def has_change_permission(self, r, obj=None): return False
    def has_delete_permission(self, r, obj=None): return False
    def get_queryset(self, r):
        qs = super().get_queryset(r); return qs if r.user.is_superuser or r.user.sees_all_clients else qs.filter(client__relationship_manager=r.user)


@admin.register(ServiceRequest)
class SRA(RO):
    list_display = ("number", "client", "request_type", "status", "received_on")


@admin.register(Complaint)
class CA(RO):
    list_display = ("number", "client", "category", "severity", "status", "target_date")
