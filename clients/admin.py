from django.contrib import admin
from django.utils.html import format_html
from django.urls import reverse
from onboarding.models import generate_checklist
from documents.models import Document
from documents.pdf import client_profile_pdf
from .models import Client, FamilyMember


class FamilyInline(admin.TabularInline):
    model = FamilyMember
    fk_name = "client"
    extra = 0


@admin.register(Client)
class ClientAdmin(admin.ModelAdmin):
    list_display = ("client_code", "name", "client_type", "lifecycle_stage", "stage_status",
                    "relationship_manager", "masked_pan")
    list_filter = ("client_type", "lifecycle_stage", "stage_status", "onboarding_complete", "marketing_consent")
    search_fields = ("client_code", "name", "pan", "email", "mobile")
    readonly_fields = ("client_code", "timeline_link")
    actions = ["regenerate_checklist", "make_profile_pdf"]

    @admin.display(description="Timeline")
    def timeline_link(self, obj):
        return format_html('<a href="{}" target="_blank">Open client timeline</a>', reverse("client_timeline", args=[obj.pk])) if obj.pk else "-"

    @admin.action(description="Generate / refresh onboarding checklist")
    def regenerate_checklist(self, request, qs):
        for c in qs: generate_checklist(c, request.user)

    @admin.action(description="Generate client profile PDF")
    def make_profile_pdf(self, request, qs):
        for c in qs:
            doc, _ = Document.objects.get_or_create(client=c, doc_type="profile_summary", defaults={"title": "Client profile summary"})
            doc.add_version(client_profile_pdf(c), request.user, note="Generated")
    inlines = [FamilyInline]

    # record-level permissions
    def get_queryset(self, request):
        return super().get_queryset(request).for_user(request.user)

    def save_model(self, request, obj, form, change):
        if request.user.is_read_only:
            raise PermissionError("Read-only role.")
        creating = obj._state.adding
        obj.save(_user=request.user)
        if creating:
            generate_checklist(obj, request.user)

    def has_change_permission(self, request, obj=None):
        return super().has_change_permission(request, obj) and not request.user.is_read_only

    def has_add_permission(self, request):
        return super().has_add_permission(request) and not request.user.is_read_only

    def has_delete_permission(self, request, obj=None):
        return False
