from django.core.management.base import BaseCommand

from apps.outbox.runner import run_pending_jobs


class Command(BaseCommand):
    help = "Claim and synchronously process outbox jobs for the Phase 1 draft."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=20)

    def handle(self, *args, **options):
        summary = run_pending_jobs(limit=options["limit"])
        self.stdout.write(
            self.style.SUCCESS(
                "processed "
                f"{summary.processed} job(s): {summary.succeeded} succeeded, "
                f"{summary.failed} failed, {summary.lease_lost} lease lost"
            )
        )
