from django.contrib.auth.models import AbstractUser, Group
from django.db import models


class Role(models.Model):
    """Roles are data, so admins can create more than the six defaults."""
    name = models.CharField(max_length=60, unique=True)
    is_system = models.BooleanField(default=False)
    group = models.OneToOneField(Group, on_delete=models.PROTECT, related_name="role", null=True, blank=True)
    # Record-level scope: 'all' sees every client; 'own' only clients where user is the RM.
    CLIENT_SCOPES = [("all", "All clients"), ("own", "Own clients only")]
    client_scope = models.CharField(max_length=5, choices=CLIENT_SCOPES, default="own")
    read_only = models.BooleanField(default=False)

    def __str__(self):
        return self.name

    def save(self, *a, **kw):
        if not self.group_id:
            self.group, _ = Group.objects.get_or_create(name=f"role:{self.name}")
        super().save(*a, **kw)


class User(AbstractUser):
    role = models.ForeignKey(Role, null=True, blank=True, on_delete=models.PROTECT, related_name="users")

    def save(self, *a, **kw):
        # Everyone except Relationship Managers may open the Administration area (their permissions still limit what they see).
        if self.role and self.role.name != 'Relationship Manager' and not self.is_staff: self.is_staff = True
        super().save(*a, **kw)
        # keep Django group membership in sync with the role
        if self.role and self.role.group:
            self.groups.set([self.role.group])

    @property
    def sees_all_clients(self):
        return self.is_superuser or (self.role is not None and self.role.client_scope == "all")

    @property
    def is_read_only(self):
        return self.role is not None and self.role.read_only
