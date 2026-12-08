from django.core.management.base import BaseCommand
from proposals.services import expire_overdue


class Command(BaseCommand):
    help = "Mark issued proposals past their validity date as expired (never as accepted). Schedule daily."
    def handle(self, *a, **kw): self.stdout.write(f"{expire_overdue()} proposal(s) expired.")
