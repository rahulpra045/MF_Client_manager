from django.contrib import admin
from .models import ReviewRecord, ReviewActionPoint


def scoped(request, qs, path):
    return qs if request.user.is_superuser or request.user.sees_all_clients else qs.filter(**{path: request.user})


@admin.register(ReviewRecord)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ("client", "financial_year", "version", "review_date", "portfolio_value", "risk_category", "created_by")
    list_filter = ("financial_year",); search_fields = ("client__name", "client__client_code")
    def get_queryset(self, r): return scoped(r, super().get_queryset(r), "client__relationship_manager")
    def has_add_permission(self, request): return False        # added from the client's Reviews page or by import
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False


@admin.register(ReviewActionPoint)
class ActionPointAdmin(admin.ModelAdmin):
    list_display = ("text", "review", "owner", "due_date", "status"); list_filter = ("status",)
    def get_queryset(self, r): return scoped(r, super().get_queryset(r), "review__client__relationship_manager")
    def save_model(self, request, obj, form, change): obj.save(_user=request.user)
    def has_delete_permission(self, request, obj=None): return False
