from django.contrib import admin
from .models import ClientChecklistItem


@admin.register(ClientChecklistItem)
class ChecklistAdmin(admin.ModelAdmin):
    list_display = ("client", "label", "required", "status", "updated_by", "updated_at")
    list_filter = ("status", "required")
    search_fields = ("client__name", "client__client_code", "label")
    readonly_fields = ("client", "code", "label", "required", "doc_type", "updated_by", "updated_at")
    actions = ["mark_completed", "mark_follow_up"]
    def has_add_permission(self, request): return False
    def has_delete_permission(self, request, obj=None): return False
    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs if request.user.is_superuser or request.user.sees_all_clients else qs.filter(client__relationship_manager=request.user)
    def save_model(self, request, obj, form, change):
        obj.set_status(obj.status, request.user, obj.note)
    @admin.action(description="Mark selected as completed")
    def mark_completed(self, request, qs):
        for i in qs: i.set_status("completed", request.user)
    @admin.action(description="Mark selected as follow-up")
    def mark_follow_up(self, request, qs):
        for i in qs: i.set_status("follow_up", request.user)
