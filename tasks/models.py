from django.conf import settings
from django.db import models
from django.db.models import Q


class Task(models.Model):
    OPEN, DONE, SNOOZED, RESOLVED = "open", "done", "snoozed", "auto_resolved"
    STATUSES = [(OPEN, "Open"), (DONE, "Done"), (SNOOZED, "Snoozed"), (RESOLVED, "Resolved automatically")]
    PRIORITIES = [(1, "High"), (2, "Medium"), (3, "Low")]
    title = models.CharField(max_length=250)
    detail = models.TextField(blank=True)
    category = models.CharField(max_length=40, db_index=True)           # rule key, or "manual"
    priority = models.PositiveSmallIntegerField(choices=PRIORITIES, default=2)
    due_date = models.DateField(null=True, blank=True, db_index=True)
    remind_on = models.DateField(null=True, blank=True)
    client = models.ForeignKey("clients.Client", null=True, blank=True, on_delete=models.PROTECT, related_name="tasks")
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="tasks")
    status = models.CharField(max_length=14, choices=STATUSES, default=OPEN, db_index=True)
    auto = models.BooleanField(default=False)
    dedupe_key = models.CharField(max_length=120, blank=True, db_index=True)
    link = models.CharField(max_length=200, blank=True)                 # where to act
    snooze_until = models.DateField(null=True, blank=True)
    outcome_note = models.CharField(max_length=400, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["priority", "due_date", "-created_at"]
        permissions = [("manage_tasks", "Can create, reassign and close tasks")]
        constraints = [models.UniqueConstraint(fields=["dedupe_key"], condition=Q(status="open") & ~Q(dedupe_key=""), name="uniq_open_task_key")]

    def __str__(self): return self.title
    def delete(self, *a, **kw): raise PermissionError("Tasks are never deleted; close them.")
