import calendar
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.db.models import Sum

from .models import Advance, Attendance, Employee, PayrollRun, shift_duration_hours


class InvalidMonthYear(ValueError):
    """Raised when a month_year string isn't a valid 'YYYY-MM'."""


def parse_month_year(value):
    """Parse a 'YYYY-MM' string into (year, month). Raises InvalidMonthYear."""
    parts = (value or '').split('-')
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        raise InvalidMonthYear(f'Invalid month_year "{value}" — expected format YYYY-MM, e.g. 2026-07.')
    year, month = int(parts[0]), int(parts[1])
    if not (1 <= month <= 12):
        raise InvalidMonthYear(f'Invalid month "{month:02d}" in "{value}" — must be 01-12.')
    return year, month


def is_working_day(a_date):
    """
    Phase 0.2 stub: every calendar day counts as a working day for now
    (no weekly off-days or holiday calendar configured). If the business
    doesn't actually expect work every day of the week, this is the one
    place to change — e.g. to exclude Sundays:

        return a_date.weekday() != 6

    or to check against a Holiday model in the future.
    """
    return True


def round2(value):
    return Decimal(value).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def run_payroll_for_month(month_year_input, include_inactive=False):
    """
    Step 4.2 / 9.1: calculate and store PayrollRun rows for every
    (active, unless include_inactive) employee for one month.

    Shared by both the `run_payroll` management command and the in-app
    "Run Payroll" page (Step 9.1 — a packaged desktop app has no
    terminal, so this needs to be reachable as a button too), so the
    payroll math only lives in exactly one place.

    Returns a dict: {'month_year', 'processed', 'skipped_not_yet_joined', 'total_employees'}
    Raises InvalidMonthYear if month_year_input isn't parseable.
    """
    year, month = parse_month_year(month_year_input)
    month_year = f"{year:04d}-{month:02d}"  # normalize e.g. "2026-7" -> "2026-07"
    _, days_in_month = calendar.monthrange(year, month)
    period_start = date(year, month, 1)
    period_end = date(year, month, days_in_month)

    employees = Employee.objects.all() if include_inactive else Employee.objects.filter(active=True)
    employees = employees.order_by('name')

    processed = 0
    skipped_not_yet_joined = 0

    for emp in employees:
        # Step 4.3: don't score someone against days before they joined.
        emp_period_start = max(period_start, emp.join_date)
        if emp_period_start > period_end:
            # Joined after this month entirely -- nothing to pay yet.
            skipped_not_yet_joined += 1
            continue

        # --- Scheduled hours: computed from the calendar + the
        # employee's shift length, NOT summed from existing Attendance
        # rows. This matters: a day with no Attendance row at all (an
        # employee who simply didn't show up, and nobody logged
        # anything for that date) still has to count as a scheduled,
        # unworked day -- otherwise absences would silently vanish
        # from the denominator instead of dragging the percentage
        # down. Attendance rows are only the record of what was
        # actually worked (Step 4.1's hours_worked), summed below.
        scheduled_hours_per_day = shift_duration_hours(emp.shift_start, emp.shift_end)
        working_days = 0
        d = emp_period_start
        while d <= period_end:
            if is_working_day(d):
                working_days += 1
            d += timedelta(days=1)
        total_scheduled = round2(Decimal(working_days) * scheduled_hours_per_day)

        worked_total = Attendance.objects.filter(
            employee=emp, work_date__gte=emp_period_start, work_date__lte=period_end,
        ).aggregate(total=Sum('hours_worked'))['total'] or Decimal('0')
        total_worked = round2(worked_total)

        if total_scheduled > 0:
            pct = min(Decimal('100'), (total_worked / total_scheduled) * 100)
        else:
            pct = Decimal('0')
        pct = round2(pct)

        gross = round2(emp.monthly_salary * (pct / 100))

        # Step 0.4 default: advances *dated* in this month are
        # deducted from this month's pay.
        total_advances = Advance.objects.filter(
            employee=emp, date_given__gte=period_start, date_given__lte=period_end,
        ).aggregate(total=Sum('amount'))['total'] or Decimal('0')
        total_advances = round2(total_advances)

        net = gross - total_advances

        PayrollRun.objects.update_or_create(
            employee=emp,
            month_year=month_year,
            defaults=dict(
                total_scheduled_hours=total_scheduled,
                total_worked_hours=total_worked,
                attendance_pct=pct,
                gross_salary=gross,
                total_advances=total_advances,
                net_salary=net,
            ),
        )
        processed += 1

    return {
        'month_year': month_year,
        'processed': processed,
        'skipped_not_yet_joined': skipped_not_yet_joined,
        'total_employees': employees.count(),
    }
