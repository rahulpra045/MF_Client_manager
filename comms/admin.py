from django.contrib import admin
from core.services import audit
from .models import EmailTemplate, OutboundEmail, Campaign


@admin.register(EmailTemplate)
class TemplateAdmin(admin.ModelAdmin):
    list_display = ("name", "key", "category", "active", "updated_at"); list_filter = ("category", "active")
    def has_delete_permission(self, request, obj=None): return False
    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change); audit(request.user, "template_saved", obj, after={"key": obj.key, "subject": obj.subject})


@admin.register(OutboundEmail)
class OutAdmin(admin.ModelAdmin):
    list_display = ("created_at", "to_address", "subject", "status", "attempts"); list_filter = ("status", "category")
    def has_add_permission(self, r): return False
    def has_change_permission(self, r, obj=None): return False
    def has_delete_permission(self, r, obj=None): return False


@admin.register(Campaign)
class CampAdmin(admin.ModelAdmin):
    list_display = ("name", "template", "status", "queued_count")
    def has_add_permission(self, r): return False
    def has_change_permission(self, r, obj=None): return False
    def has_delete_permission(self, r, obj=None): return False
