from django.contrib import admin
from .models import AuditEvent, TimelineEvent, ConfigItem, ConfigVersion


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False


@admin.register(AuditEvent)
class AuditEventAdmin(ReadOnlyAdmin):
    list_display = ("at", "user", "action", "entity_type", "entity_id")
    list_filter = ("action", "entity_type")
    search_fields = ("entity_id", "note")


@admin.register(TimelineEvent)
class TimelineEventAdmin(ReadOnlyAdmin):
    list_display = ("at", "client", "kind", "summary")
    list_filter = ("kind",)


class VersionInline(admin.TabularInline):
    model = ConfigVersion
    extra = 0
    readonly_fields = ("version", "status", "effective_from", "created_by", "reviewed_by", "reviewed_at")
    fields = readonly_fields
    can_delete = False
    def has_add_permission(self, request, obj=None): return False


@admin.register(ConfigItem)
class ConfigItemAdmin(admin.ModelAdmin):
    list_display = ("key", "title", "domain", "requires_approval")
    list_filter = ("domain",)
    inlines = [VersionInline]

    def get_queryset(self, request):
        from . import features
        hidden = [d for d, m in features.DOMAIN_MODULE.items() if not features.on(m)]      # settings of switched-off modules are not shown
        return super().get_queryset(request).exclude(domain__in=hidden)
