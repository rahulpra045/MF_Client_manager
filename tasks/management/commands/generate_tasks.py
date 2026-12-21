from django.core.management.base import BaseCommand
from tasks.engine import generate


class Command(BaseCommand):
    help = "Create/refresh automatic tasks. Schedule daily (Windows Task Scheduler)."
    def handle(self, *a, **kw): self.stdout.write(str(generate()))
