from django.core.management.base import BaseCommand, CommandError

from attendance.payroll import InvalidMonthYear, run_payroll_for_month


class Command(BaseCommand):
    help = (
        "Calculate and store PayrollRun rows for a given month (YYYY-MM), "
        "using the June_2026.xlsx-style calculation (days/hours + Advance/Loan/EOBI). "
        "Safe to re-run for the same month -- existing PayrollRun rows are "
        "updated in place, not duplicated. Same calculation as the in-app "
        "'Run Payroll' page under Payroll Runs."
    )

    def add_arguments(self, parser):
        parser.add_argument('month_year', type=str, help="Month to run payroll for, e.g. 2026-07")
        parser.add_argument(
            '--include-inactive',
            action='store_true',
            help="Also run payroll for inactive employees (e.g. someone who left mid-month).",
        )

    def handle(self, *args, **options):
        try:
            result = run_payroll_for_month(
                options['month_year'], include_inactive=options['include_inactive']
            )
        except InvalidMonthYear as exc:
            raise CommandError(str(exc))

        if result['total_employees'] == 0:
            self.stdout.write(self.style.WARNING('No employees to run payroll for.'))
            return

        summary = f"Payroll run complete for {result['month_year']} — {result['processed']} employee(s) processed."
        if result['skipped_not_yet_joined']:
            summary += f" {result['skipped_not_yet_joined']} skipped (joined after this month)."
        if result['skipped_locked']:
            summary += f" {result['skipped_locked']} skipped (locked -- already finalized)."
        self.stdout.write(self.style.SUCCESS(summary))
