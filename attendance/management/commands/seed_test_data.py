import calendar
from datetime import date, time

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from attendance.models import Advance, Attendance, Employee


class Command(BaseCommand):
    help = (
        "Phase 6.1/6.2 helper: creates a small set of test employees and a "
        "full month of attendance covering the standard edge cases (an "
        "absent day, a late arrival, an overnight shift, an employee who "
        "joined mid-month, an advance taken mid-month, an employee with "
        "zero attendance all month) so you have something real to run "
        "`run_payroll` against and check by hand. Refuses to run if you "
        "already have real Employee data, unless you pass --force."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            'month_year', type=str, nargs='?', default=None,
            help="Month to generate test data for, e.g. 2026-07 (defaults to this month).",
        )
        parser.add_argument(
            '--force', action='store_true',
            help="Create test employees even if Employee rows already exist. "
                 "Test employee names are prefixed '[TEST]' so they're easy to find and delete later.",
        )
        parser.add_argument(
            '--wipe', action='store_true',
            help="Delete all existing '[TEST]'-prefixed employees (and their attendance/advances/payroll "
                 "rows, via cascade) before seeding again. Safe to combine with a fresh run.",
        )

    def handle(self, *args, **options):
        if options['month_year']:
            try:
                year_str, month_str = options['month_year'].split('-')
                year, month = int(year_str), int(month_str)
            except ValueError:
                raise CommandError('month_year must look like "2026-07"')
        else:
            today = date.today()
            year, month = today.year, today.month
        month_year = f"{year:04d}-{month:02d}"
        _, days_in_month = calendar.monthrange(year, month)

        if options['wipe']:
            deleted, _ = Employee.objects.filter(name__startswith='[TEST]').delete()
            self.stdout.write(self.style.WARNING(f"Wiped {deleted} existing [TEST] record(s)."))

        if Employee.objects.filter(name__startswith='[TEST]').exists():
            raise CommandError(
                "Test employees from a previous run already exist. Re-run with --wipe to clear "
                "them out first (e.g. `python manage.py seed_test_data --wipe`)."
            )

        real_employees_exist = Employee.objects.exclude(name__startswith='[TEST]').exists()
        if real_employees_exist and not options['force']:
            raise CommandError(
                "Real Employee data already exists. Re-run with --force if you really want to add "
                "test employees alongside it (they're prefixed '[TEST]' so they're easy to tell apart "
                "and clean up with --wipe later), or run this on a throwaway/dev database instead."
            )

        with transaction.atomic():
            perfect = Employee.objects.create(
                name='[TEST] Perfect Attendance', shift_start=time(9, 0), shift_end=time(17, 0),
                monthly_salary=50000, join_date=date(2025, 1, 1),
            )
            for day in range(1, days_in_month + 1):
                Attendance.objects.create(
                    employee=perfect, work_date=date(year, month, day),
                    actual_in=time(9, 0), actual_out=time(17, 0),
                )

            absentee = Employee.objects.create(
                name='[TEST] Some Absences', shift_start=time(9, 0), shift_end=time(17, 0),
                monthly_salary=40000, join_date=date(2025, 1, 1),
            )
            for day in range(1, days_in_month + 1):
                if day % 5 == 0:
                    continue  # no Attendance row at all -- a genuine no-show
                Attendance.objects.create(
                    employee=absentee, work_date=date(year, month, day),
                    actual_in=time(9, 0), actual_out=time(17, 0),
                )

            mixed = Employee.objects.create(
                name='[TEST] Late Arrival + Overtime', shift_start=time(9, 0), shift_end=time(17, 0),
                monthly_salary=45000, join_date=date(2025, 1, 1),
            )
            for day in range(1, days_in_month + 1):
                d = date(year, month, day)
                if day == min(10, days_in_month):
                    Attendance.objects.create(employee=mixed, work_date=d, actual_in=time(9, 0), actual_out=time(20, 0))  # overtime, should cap
                elif day == min(15, days_in_month):
                    Attendance.objects.create(employee=mixed, work_date=d, actual_in=time(11, 0), actual_out=time(17, 0))  # 2h late
                else:
                    Attendance.objects.create(employee=mixed, work_date=d, actual_in=time(9, 0), actual_out=time(17, 0))
            Advance.objects.create(employee=mixed, date_given=date(year, month, min(5, days_in_month)), amount=2000, note='[TEST] mid-month advance')

            join_day = min(20, days_in_month)
            joiner = Employee.objects.create(
                name='[TEST] Mid-Month Joiner', shift_start=time(9, 0), shift_end=time(17, 0),
                monthly_salary=36000, join_date=date(year, month, join_day),
            )
            for day in range(join_day, days_in_month + 1):
                Attendance.objects.create(
                    employee=joiner, work_date=date(year, month, day),
                    actual_in=time(9, 0), actual_out=time(17, 0),
                )

            Employee.objects.create(
                name='[TEST] Overnight Shift, Zero Attendance', shift_start=time(22, 0), shift_end=time(6, 0),
                monthly_salary=42000, join_date=date(2025, 1, 1),
            )  # deliberately no Attendance rows -- total no-show test case

            Employee.objects.create(
                name='[TEST] Inactive (Left Company)', shift_start=time(9, 0), shift_end=time(17, 0),
                monthly_salary=30000, join_date=date(2025, 1, 1), active=False,
            )

        self.stdout.write(self.style.SUCCESS(
            f"Seeded 6 [TEST] employees with attendance for {month_year}. "
            f"Now run: python manage.py run_payroll {month_year}"
        ))
        self.stdout.write(
            "Expected results to check by hand: Perfect Attendance -> 100%. "
            "Some Absences -> ~80.6% (6 no-show days out of the month). "
            "Late Arrival + Overtime -> just under 100% (overtime day capped, late day docked). "
            "Mid-Month Joiner -> 100% (only scored from their join date). "
            "Overnight Shift, Zero Attendance -> 0%. "
            "Inactive (Left Company) -> excluded unless you pass --include-inactive to run_payroll."
        )
