from django.core.management.base import BaseCommand
from comms.services import process_outbox, queue_birthdays


class Command(BaseCommand):
    help = "Send due emails (and queue today's birthday greetings). Schedule every 5-10 minutes."
    def handle(self, *a, **kw):
        n = queue_birthdays()
        self.stdout.write(f"birthdays queued: {n}; {process_outbox()}")
