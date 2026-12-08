from django.contrib import admin
from .models import ImportBatch


@admin.register(ImportBatch)
class BatchAdmin(admin.ModelAdmin):
    list_display = ("id", "kind", "filename", "status", "total_rows", "error_rows", "uploaded_by", "uploaded_at")
    list_filter = ("kind", "status")
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False
