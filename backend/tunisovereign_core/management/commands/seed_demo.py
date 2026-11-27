"""
python manage.py seed_demo [--n-proposals 30]

Idempotent demo data for `docker compose up`: the four demo accounts, the municipalities,
a reproducible batch of simulated proposals, votes and milestone reports.

- milestones go through the ORM, so the ML signals create real AnomalyEvents;
- votes are bulk-inserted (no per-vote detection, created_at = now).
Demo password: DEMO_PASSWORD; when unset a random one is generated and printed once.
"""
import csv
import os
import secrets
import tempfile
from pathlib import Path

from django.core.management.base import BaseCommand
from django.utils.dateparse import parse_datetime

from backend.tunisovereign_core.models import MilestoneReport, Proposal, StakeholderUser, Vote
from simulator.tunisian_simulator import generate_dataset, seed_django_proposals

DEMO_USERS = [
    ("demo_citizen", StakeholderUser.Role.CITIZEN),
    ("demo_auditor", StakeholderUser.Role.MUNICIPAL_AUDITOR),
    ("demo_admin", StakeholderUser.Role.NATIONAL_ADMIN),
    ("demo_agent", StakeholderUser.Role.AGENT_SERVICE),
]


class Command(BaseCommand):
    help = "Create demo users, municipalities and simulated data (idempotent)."

    def add_arguments(self, parser):
        parser.add_argument("--n-proposals", type=int, default=30)

    def handle(self, *args, **options):
        password = os.getenv("DEMO_PASSWORD", "")
        generated = not password
        if generated:  # never ship a fixed default password
            password = secrets.token_urlsafe(12)
        for username, role in DEMO_USERS:
            user, created = StakeholderUser.objects.get_or_create(
                username=username, defaults={"role": role, "municipality": "Kasserine"}
            )
            if created:
                user.set_password(password)
                user.save()

        with tempfile.TemporaryDirectory() as tmp:
            generate_dataset(n_proposals=options["n_proposals"], output_dir=tmp)

            def rows(name):
                with (Path(tmp) / name).open(encoding="utf-8") as handle:
                    return list(csv.DictReader(handle))

            summary = seed_django_proposals(rows("proposals.csv"))  # replaces SIM-* proposals
            by_code = {p.project_code: p for p in Proposal.objects.filter(project_code__startswith="SIM-")}

            Vote.objects.filter(proposal__in=by_code.values()).delete()
            Vote.objects.bulk_create(
                [
                    Vote(proposal=by_code[r["proposal_code"]], voter_hash=r["voter_hash"],
                         amount_tnd=float(r["amount_tnd"]))
                    for r in rows("votes.csv") if r["proposal_code"] in by_code
                ],
                ignore_conflicts=True,
            )
            milestones = [r for r in rows("milestones.csv") if r["project_code"] in by_code]
            for r in milestones:
                MilestoneReport.objects.create(
                    proposal=by_code[r["project_code"]], timestamp=parse_datetime(r["timestamp"]),
                    progress_pct=float(r["progress_pct"]), paid_pct=float(r["paid_pct"]),
                    photo_hash=r["photo_hash"], latitude=float(r["latitude"]),
                    longitude=float(r["longitude"]), ingestion_protocol="seed",
                )
        if generated:
            self.stdout.write(f"Demo accounts created with the generated password: {password}")
        self.stdout.write(self.style.SUCCESS(
            f"Seeded {summary['proposals']} proposals, {len(milestones)} milestones, "
            f"{Vote.objects.count()} votes; demo users ready."
        ))
