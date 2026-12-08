from django import forms
from django.contrib import admin
from .models import Document, DocumentVersion, doc_types


class DocumentForm(forms.ModelForm):
    upload = forms.FileField(required=False, label="Upload file (creates a new version)")
    version_note = forms.CharField(required=False, max_length=300)

    class Meta:
        model = Document
        fields = ("client", "doc_type", "title", "status")

    def clean_doc_type(self):
        t = self.cleaned_data["doc_type"]
        if t not in doc_types() and t != "profile_summary":
            raise forms.ValidationError(f"Unknown document type. Allowed: {', '.join(doc_types())}")
        return t

    def clean(self):
        data = super().clean()
        if not self.instance.pk and not data.get("upload"):
            raise forms.ValidationError("Choose a file to upload for a new document.")
        return data


class VersionInline(admin.TabularInline):
    model = DocumentVersion
    extra = 0
    readonly_fields = ("version", "original_name", "sha256", "size", "uploaded_by", "uploaded_at", "note")
    fields = readonly_fields
    can_delete = False
    def has_add_permission(self, request, obj=None): return False


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    form = DocumentForm
    list_display = ("client", "doc_type", "title", "status", "created_at")
    list_filter = ("doc_type", "status")
    search_fields = ("title", "client__name", "client__client_code")
    inlines = [VersionInline]

    def has_delete_permission(self, request, obj=None): return False

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs if request.user.is_superuser or request.user.sees_all_clients else qs.filter(client__relationship_manager=request.user)

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        f = form.cleaned_data.get("upload")
        if f:
            try:
                obj.add_version(f, request.user, note=form.cleaned_data.get("version_note", ""))
            except ValueError as e:
                self.message_user(request, str(e), level="error")
