import calendar
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Sum

from .models import (
    Advance, Attendance, DailyPayrollRun, EOBISettings, Employee, Holiday,
    Loan, PayrollRun, WeeklyPayrollRun, shift_duration_hours,
)


OVERTIME_MULTIPLIER = Decimal('1.5')  # Global default rate — same for every employee.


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


def round2(value):
    return Decimal(value).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def _to_decimal(value):
    """
    Coerce a caller-supplied number to Decimal safely. Goes via str()
    for anything that isn't already a Decimal, so a plain float (e.g.
    Decimal(0.1)) can't sneak in binary floating-point artifacts before
    the value gets rounded.
    """
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def calculate_overtime_pay(employee, month_year, overtime_hours, multiplier=None):
    """
    Overtime pay for one employee for one month, entered as a single
    reported total (not derived from Attendance).

    Hourly rate = monthly_salary / (days in month x the employee's own
    scheduled shift hours/day). Using the employee's actual shift length
    (rather than a flat 8-hour day) keeps the rate fair across employees
    on different shift lengths.

    Weighted hours = overtime_hours x multiplier (default 1.5x, the
    OVERTIME_MULTIPLIER global default).
    Overtime pay = hourly_rate x weighted_hours.

    Returns a dict with every intermediate figure so a slip can show its
    work: {'month_year', 'days_in_month', 'hours_per_day', 'overtime_hours',
    'multiplier', 'weighted_hours', 'hourly_rate', 'overtime_pay'}.
    Raises InvalidMonthYear if month_year isn't parseable.
    """
    if multiplier is None:
        multiplier = OVERTIME_MULTIPLIER
    multiplier = _to_decimal(multiplier)

    year, month = parse_month_year(month_year)
    month_year = f"{year:04d}-{month:02d}"
    _, days_in_month = calendar.monthrange(year, month)
    hours_per_day = shift_duration_hours(employee.shift_start, employee.shift_end)

    overtime_hours = round2(_to_decimal(overtime_hours))
    weighted_hours = round2(overtime_hours * multiplier)

    if days_in_month > 0 and hours_per_day > 0 and employee.monthly_salary is not None:
        hourly_rate_exact = employee.monthly_salary / (Decimal(days_in_month) * hours_per_day)
    else:
        # Weekly/Daily-paid employees have no monthly_salary to derive an
        # hourly rate from -- overtime as computed here only applies to
        # Monthly-paid employees.
        hourly_rate_exact = Decimal('0')

    # Overtime pay is computed from the *unrounded* hourly rate (matching
    # the sample sheet's formula, e.g. "=I5/31/8*I7") — only the displayed
    # hourly_rate is rounded for readability, so it doesn't itself
    # introduce rounding error into the final pay figure.
    overtime_pay = round2(hourly_rate_exact * weighted_hours)
    hourly_rate = round2(hourly_rate_exact)

    return {
        'month_year': month_year,
        'days_in_month': days_in_month,
        'hours_per_day': hours_per_day,
        'overtime_hours': overtime_hours,
        'multiplier': multiplier,
        'weighted_hours': weighted_hours,
        'hourly_rate': hourly_rate,
        'overtime_pay': overtime_pay,
    }


def calculate_overtime_for_entry(entry, multiplier=None):
    """Convenience wrapper: run calculate_overtime_pay() for an OvertimeEntry row."""
    return calculate_overtime_pay(entry.employee, entry.month_year, entry.hours, multiplier=multiplier)


# --- Payroll calculation (June_2026.xlsx conventions) --------------------
#
# This is the only payroll calculation path. It computes gross pay using
# the Rate/CalendarDays formula confirmed from the sample workbook.


def _week_absences(employee, saturday_date, holiday_dates, worked_dates):
    """
    Look at the Monday..Saturday week ending on saturday_date and return
    (absent_count, saturday_absent) -- "absent" means zero hours worked
    on a day on/after the employee's join_date that isn't a company
    Holiday (an employee can't be "absent" before they were employed, or
    on a day they weren't expected to work anyway).

    holiday_dates/worked_dates are pre-fetched sets covering (at least)
    this week -- see calculate_days_hours(), which fetches them once per
    employee/period instead of re-querying per Sunday.

    Deliberately ignores period_start/period_end -- this looks at the
    real calendar week even if part of it falls outside the payroll
    period being calculated (e.g. a new joiner's first partial week, or
    a month that doesn't start on a Monday), per the confirmed rule.
    """
    monday_date = saturday_date - timedelta(days=5)
    start = max(monday_date, employee.join_date)
    if start > saturday_date:
        return 0, False  # Not yet employed at any point in this week.

    absent_count = 0
    saturday_absent = False
    d = start
    while d <= saturday_date:
        if d not in worked_dates and d not in holiday_dates:
            absent_count += 1
            if d == saturday_date:
                saturday_absent = True
        d += timedelta(days=1)

    return absent_count, saturday_absent


def is_sunday_forfeited(employee, sunday_date, holiday_dates, worked_dates):
    """
    A Sunday's free-day credit is forfeited (that Sunday counts as
    absent, not free) if, in the Monday-Saturday week immediately
    preceding it, the employee was absent (zero hours worked) on the
    Saturday, or absent on 2 or more days total.

    This applies to Sundays only -- a company Holiday is always
    credited regardless of the preceding week's attendance.

    holiday_dates/worked_dates -- see _week_absences().
    """
    saturday_date = sunday_date - timedelta(days=1)
    absent_count, saturday_absent = _week_absences(employee, saturday_date, holiday_dates, worked_dates)
    return saturday_absent or absent_count >= 2


def count_free_days(employee, period_start, period_end, holiday_dates, worked_dates):
    """
    Count calendar days in [period_start, period_end] that are free and
    therefore auto-credited as paid days regardless of attendance:

    - Every company Holiday, always.
    - Every Sunday -- UNLESS that Sunday's credit is forfeited by the
      preceding week's attendance (see is_sunday_forfeited): 2+ absent
      days that week, or an absence on the Saturday immediately before it.

    A date that's both a Sunday and a Holiday still counts once, and
    always counts (the Holiday credit isn't forfeitable, so it wins even
    if that Sunday would otherwise have been forfeited).

    A date that already has recorded worked hours (present in
    worked_dates) is never also credited as a free day here -- it's
    already being paid for through the worked-hours side of the
    calculation (see calculate_days_hours), so crediting it again here
    would double-pay that day. In the ordinary case this never triggers
    (no one clocks in on a Sunday/Holiday), but it protects against bad
    data (a stray Attendance row on a Sunday) silently overpaying.

    holiday_dates/worked_dates -- see _week_absences().
    """
    free_days = 0
    d = period_start
    while d <= period_end:
        if d in worked_dates:
            d += timedelta(days=1)
            continue
        if d in holiday_dates:
            free_days += 1
        elif d.weekday() == 6 and not is_sunday_forfeited(employee, d, holiday_dates, worked_dates):
            free_days += 1
        d += timedelta(days=1)
    return free_days


def calculate_days_hours(employee, period_start, period_end):
    """
    Convert an employee's raw worked hours over a period into the
    (days, leftover_hours) figure the payslip displays -- e.g. "46 worked
    hours -> 5 days, 6 hours, plus 1 free Sunday -> 6 days, 6 hours".

    1. Sum Attendance.hours_worked over the period (already capped per
       day at scheduled hours by Attendance.save(), so no further
       capping needed here).
    2. worked_days, leftover_hours = divmod(total_worked_hours,
       shift_hours_per_day) -- floor division, the employee's own shift
       length as the divisor.
    3. free_days (Holidays, plus non-forfeited Sundays -- see
       count_free_days/is_sunday_forfeited) are added on top, auto-credited
       regardless of this period's own attendance -- except a day that
       already has worked hours recorded, which is never also counted as
       a free day (see count_free_days) so it isn't paid twice.
    4. total_days = worked_days + free_days.

    Note this divisor (the employee's own shift length) is also what
    calculate_pay() below now uses to value leftover hours -- the two
    used to differ (this function used the employee's shift length,
    while calculate_pay had a hard-coded /8), which silently over- or
    under-valued leftover hours for anyone not on an 8-hour shift. See
    calculate_pay()'s docstring for the detail; they're deliberately the
    same divisor now.

    Holiday/Attendance rows are fetched once here for the whole period
    (plus the up-to-6-day lookback that Sunday-forfeiture checks need)
    rather than re-queried per Sunday, to avoid an N+1 query pattern
    across a month's worth of Sundays.

    Returns (total_days, leftover_hours) as Decimals.
    """
    shift_hours_per_day = shift_duration_hours(employee.shift_start, employee.shift_end)

    # The earliest Sunday in the period can look back as far as the
    # Monday of its preceding week, i.e. up to 6 days before period_start.
    lookback_start = period_start - timedelta(days=6)

    attendance_rows = list(
        Attendance.objects.filter(
            employee=employee, work_date__gte=lookback_start, work_date__lte=period_end,
        ).values_list('work_date', 'hours_worked')
    )
    worked_dates = {work_date for work_date, hours in attendance_rows if hours and hours > 0}
    total_worked_hours = sum(
        (hours for work_date, hours in attendance_rows if period_start <= work_date <= period_end),
        Decimal('0'),
    )

    holiday_dates = set(
        Holiday.objects.filter(date__gte=lookback_start, date__lte=period_end)
        .values_list('date', flat=True)
    )

    if shift_hours_per_day > 0:
        worked_days, leftover_hours = divmod(total_worked_hours, shift_hours_per_day)
    else:
        worked_days, leftover_hours = Decimal('0'), total_worked_hours

    free_days = count_free_days(employee, period_start, period_end, holiday_dates, worked_dates)
    total_days = worked_days + Decimal(free_days)

    return total_days, leftover_hours


def get_eobi_amount(employee, eobi_settings=None):
    """
    Effective EOBI deduction for one employee: the per-employee override
    if one is set, else the employment-type default -- the singleton
    EOBISettings.default_amount for Permanent employees, 0 for
    Casual/Temporary (confirmed against the sample: ~Rs. 370/month for
    Permanent, 0 for casual).

    eobi_settings can be passed in (the already-fetched singleton row)
    so a caller processing many employees in one go -- run_payroll_for_month
    below -- only fetches it once instead of once per employee. Falls
    back to fetching it itself for a standalone call.
    """
    if employee.eobi_override is not None:
        return round2(employee.eobi_override)
    if employee.employment_type == Employee.PERMANENT:
        if eobi_settings is None:
            eobi_settings = EOBISettings.get_solo()
        return round2(eobi_settings.default_amount)
    return Decimal('0.00')


def calculate_pay(employee, month_year, eobi_settings=None):
    """
    Monthly salary for one employee for one month, per
    June_2026.xlsx's confirmed live formula (Salary Sheet rows 7-71):

        Amount = (Rate / CalendarDays x Days) + (Rate / CalendarDays / 8 x Hours)
        Net Payable = Amount - Advance - Loan Installment - EOBI

    One deliberate deviation from the sample's literal formula, plus one
    fix on top of it:
    - CalendarDays is the actual number of days in the month (this app's
      chosen convention), not the sample's hardcoded flat "/30".
    - The sample's literal "/8" has been replaced with the employee's
      own shift length (shift_duration_hours(employee.shift_start,
      employee.shift_end)) -- the same divisor calculate_days_hours()
      uses to split worked hours into days/leftover-hours in the first
      place. The sample's flat "/8" only ever matched that split for an
      8-hour shift; for anyone on a longer or shorter shift it silently
      over- or under-valued their leftover hours (e.g. a 12-hour-shift
      worker's leftover hours were paid at the 8-hour rate -- a
      systematic overpayment; a 6-hour-shift worker's leftover hours
      were paid at the same 8-hour rate -- a systematic underpayment).
      This changes payslip numbers, going forward, for anyone not on an
      exactly-8-hour shift. Flagged and fixed following an explicit
      request; if this ever needs to match the sample's literal "/8"
      again instead, that's a one-line revert of the divisor below.

    Rounding lesson from overtime (applies here too): compute every
    amount from the unrounded rate, and round only the displayed rate
    and final figures separately -- never round an intermediate value
    before the final multiplication.

    Period is clamped to [employee.join_date, period_end] for partial
    months (e.g. a new joiner). Returns None if the employee hadn't
    joined yet this month at all.

    Net payable can go negative (an over-advanced employee) -- that's
    accepted, not an error.

    eobi_settings can be passed in (the already-fetched EOBISettings
    singleton) to avoid a repeated get_solo() lookup when this is called
    for many employees in a row -- see run_payroll_for_month().

    Returns a dict of every intermediate figure so a slip can show its
    work. Raises InvalidMonthYear if month_year isn't parseable.
    """
    year, month = parse_month_year(month_year)
    month_year = f"{year:04d}-{month:02d}"
    _, days_in_month = calendar.monthrange(year, month)
    period_start = date(year, month, 1)
    period_end = date(year, month, days_in_month)

    emp_period_start = max(period_start, employee.join_date)
    if emp_period_start > period_end:
        return None  # Not yet joined this month at all.

    days, hours = calculate_days_hours(employee, emp_period_start, period_end)

    shift_hours_per_day = shift_duration_hours(employee.shift_start, employee.shift_end)

    rate = employee.monthly_salary
    if days_in_month > 0:
        rate_per_day_exact = rate / Decimal(days_in_month)
    else:
        rate_per_day_exact = Decimal('0')
    if shift_hours_per_day > 0:
        rate_per_hour_exact = rate_per_day_exact / shift_hours_per_day
    else:
        # Defensive only -- Employee.clean() rejects shift_start ==
        # shift_end via the admin, so this should never actually be 0.
        rate_per_hour_exact = Decimal('0')

    days_amount_exact = rate_per_day_exact * days
    hours_amount_exact = rate_per_hour_exact * hours
    amount = round2(days_amount_exact + hours_amount_exact)

    advance_total = Advance.objects.filter(
        employee=employee, date_given__gte=emp_period_start, date_given__lte=period_end,
    ).aggregate(total=Sum('amount'))['total'] or Decimal('0')
    advance_total = round2(advance_total)

    loan_total = Loan.objects.filter(
        employee=employee, date_given__gte=emp_period_start, date_given__lte=period_end,
    ).aggregate(total=Sum('amount'))['total'] or Decimal('0')
    loan_total = round2(loan_total)

    eobi_amount = get_eobi_amount(employee, eobi_settings=eobi_settings)

    net_payable = amount - advance_total - loan_total - eobi_amount

    return {
        'month_year': month_year,
        'days_in_month': days_in_month,
        'period_start': emp_period_start,
        'period_end': period_end,
        'rate': rate,
        'rate_per_day': round2(rate_per_day_exact),
        'rate_per_hour': round2(rate_per_hour_exact),
        'days': days,
        'hours': hours,
        'amount': amount,
        'advance': advance_total,
        'loan_installment': loan_total,
        'eobi': eobi_amount,
        'net_payable': net_payable,
    }


def run_payroll_for_month(month_year_input, include_inactive=False):
    """
    Calculate and store PayrollRun rows for every (active, unless
    include_inactive) employee for one month.

    Shared by both a management command and an in-app "Run Payroll"
    button: a packaged desktop app has no terminal, so this needs to
    be reachable both ways.

    Rows already marked locked (see PayrollRun.locked) are left
    untouched -- once a month's payroll has been paid out and locked,
    re-running "Run Payroll" for that month must not silently
    recalculate and overwrite an already-paid figure (e.g. because
    someone edited an Attendance/Advance/Loan row after the fact, or
    the company-wide EOBI default changed since).

    The whole run happens inside one transaction: if anything raises
    partway through, every PayrollRun row from this run rolls back
    rather than leaving the month half-updated.

    Returns a dict: {'month_year', 'processed', 'skipped_not_yet_joined',
    'skipped_locked', 'total_employees'}
    Raises InvalidMonthYear if month_year_input isn't parseable.
    """
    year, month = parse_month_year(month_year_input)
    month_year = f"{year:04d}-{month:02d}"

    employees = Employee.objects.all() if include_inactive else Employee.objects.filter(active=True)
    # Weekly/Daily-paid employees are handled by their own separate payroll
    # runs (run_weekly_payroll_for_week / run_daily_payroll_for_day) -- they
    # have no monthly_salary and don't go through the days/hours split
    # calculate_pay() does below.
    employees = employees.filter(pay_frequency=Employee.MONTHLY).order_by('name')

    locked_employee_ids = set(
        PayrollRun.objects.filter(month_year=month_year, locked=True)
        .values_list('employee_id', flat=True)
    )

    # Fetched once for the whole run, not once per employee -- see
    # get_eobi_amount()/calculate_pay().
    eobi_settings = EOBISettings.get_solo()

    processed = 0
    skipped_not_yet_joined = 0
    skipped_locked = 0

    with transaction.atomic():
        for emp in employees:
            if emp.id in locked_employee_ids:
                skipped_locked += 1
                continue

            result = calculate_pay(emp, month_year, eobi_settings=eobi_settings)
            if result is None:
                skipped_not_yet_joined += 1
                continue

            PayrollRun.objects.update_or_create(
                employee=emp,
                month_year=month_year,
                defaults=dict(
                    rate=result['rate'],
                    days=result['days'],
                    hours=result['hours'],
                    rate_per_day=result['rate_per_day'],
                    rate_per_hour=result['rate_per_hour'],
                    amount=result['amount'],
                    advance=result['advance'],
                    loan_installment=result['loan_installment'],
                    eobi=result['eobi'],
                    net_payable=result['net_payable'],
                ),
            )
            processed += 1

    return {
        'month_year': month_year,
        'processed': processed,
        'skipped_not_yet_joined': skipped_not_yet_joined,
        'skipped_locked': skipped_locked,
        'total_employees': employees.count(),
    }


# --- Weekly / Daily payroll (separate cadence from the monthly run) ------
#
# Weekly and Daily-paid employees have their own rate (weekly_rate /
# daily_rate) entered directly -- no conversion to/from monthly_salary,
# and no days/hours split. Each run pays that rate as-is for the period,
# minus any Advance/Loan/EOBI recorded within it.


def _rate_period_pay(employee, rate, period_start, period_end, eobi_settings=None):
    """
    Shared math for one Weekly or Daily payroll period: the given rate,
    as-is, minus Advance/Loan recorded in [period_start, period_end].

    EOBI is deliberately NOT deducted here: EOBISettings.default_amount
    (and Employee.eobi_override) are monthly figures, and there's no
    spec for how to prorate a monthly statutory contribution across a
    week or a single day. Deducting the full monthly amount on every
    run would badly over-collect (confirmed: a Permanent employee paid
    daily would otherwise lose an entire month's EOBI every single
    day). If EOBI needs to be collected from Weekly/Daily-paid
    employees, that needs an explicit prorating/cadence decision first.

    Returns a dict: {'rate', 'advance', 'loan_installment', 'eobi', 'net_payable'}.
    """
    rate = round2(_to_decimal(rate))

    advance_total = Advance.objects.filter(
        employee=employee, date_given__gte=period_start, date_given__lte=period_end,
    ).aggregate(total=Sum('amount'))['total'] or Decimal('0')
    advance_total = round2(advance_total)

    loan_total = Loan.objects.filter(
        employee=employee, date_given__gte=period_start, date_given__lte=period_end,
    ).aggregate(total=Sum('amount'))['total'] or Decimal('0')
    loan_total = round2(loan_total)

    eobi_amount = Decimal('0.00')

    net_payable = rate - advance_total - loan_total - eobi_amount

    return {
        'rate': rate,
        'advance': advance_total,
        'loan_installment': loan_total,
        'eobi': eobi_amount,
        'net_payable': net_payable,
    }


def calculate_weekly_pay(employee, week_start, eobi_settings=None):
    """
    One Weekly-paid employee's pay for the week starting week_start
    (a Monday, running through week_start + 6 days).

    employee.weekly_rate is paid as-is (no calculation/conversion),
    minus Advance/Loan/EOBI recorded during that week.

    Returns None if the employee hadn't joined yet by week_end, or isn't
    a Weekly-paid employee. Otherwise a dict with 'week_start', 'week_end',
    plus everything from _rate_period_pay().
    """
    week_end = week_start + timedelta(days=6)
    if employee.pay_frequency != Employee.WEEKLY or employee.weekly_rate is None:
        return None
    if employee.join_date > week_end:
        return None

    result = _rate_period_pay(employee, employee.weekly_rate, week_start, week_end, eobi_settings=eobi_settings)
    result['week_start'] = week_start
    result['week_end'] = week_end
    return result


def calculate_daily_pay(employee, work_date, eobi_settings=None):
    """
    One Daily-paid employee's pay for a single work_date.

    employee.daily_rate is paid as-is (no calculation/conversion),
    minus Advance/Loan/EOBI recorded on that day.

    Returns None if the employee hadn't joined yet by work_date, or isn't
    a Daily-paid employee. Otherwise a dict with 'work_date', plus
    everything from _rate_period_pay().
    """
    if employee.pay_frequency != Employee.DAILY or employee.daily_rate is None:
        return None
    if employee.join_date > work_date:
        return None

    result = _rate_period_pay(employee, employee.daily_rate, work_date, work_date, eobi_settings=eobi_settings)
    result['work_date'] = work_date
    return result


def run_weekly_payroll_for_week(week_start, include_inactive=False):
    """
    Calculate and store WeeklyPayrollRun rows for every Weekly-paid
    (active, unless include_inactive) employee for the week starting
    week_start (a Monday).

    Mirrors run_payroll_for_month(): locked rows are left untouched, and
    the whole run happens in one transaction.

    Returns a dict: {'week_start', 'week_end', 'processed',
    'skipped_not_yet_joined', 'skipped_locked', 'total_employees'}.
    """
    week_end = week_start + timedelta(days=6)

    employees = Employee.objects.filter(pay_frequency=Employee.WEEKLY)
    if not include_inactive:
        employees = employees.filter(active=True)
    employees = employees.order_by('name')

    locked_employee_ids = set(
        WeeklyPayrollRun.objects.filter(week_start=week_start, locked=True)
        .values_list('employee_id', flat=True)
    )

    eobi_settings = EOBISettings.get_solo()

    processed = 0
    skipped_not_yet_joined = 0
    skipped_locked = 0

    with transaction.atomic():
        for emp in employees:
            if emp.id in locked_employee_ids:
                skipped_locked += 1
                continue

            result = calculate_weekly_pay(emp, week_start, eobi_settings=eobi_settings)
            if result is None:
                skipped_not_yet_joined += 1
                continue

            WeeklyPayrollRun.objects.update_or_create(
                employee=emp,
                week_start=week_start,
                defaults=dict(
                    week_end=week_end,
                    rate=result['rate'],
                    advance=result['advance'],
                    loan_installment=result['loan_installment'],
                    eobi=result['eobi'],
                    net_payable=result['net_payable'],
                ),
            )
            processed += 1

    return {
        'week_start': week_start,
        'week_end': week_end,
        'processed': processed,
        'skipped_not_yet_joined': skipped_not_yet_joined,
        'skipped_locked': skipped_locked,
        'total_employees': employees.count(),
    }


def run_daily_payroll_for_day(work_date, include_inactive=False):
    """
    Calculate and store DailyPayrollRun rows for every Daily-paid
    (active, unless include_inactive) employee for one work_date.

    Mirrors run_payroll_for_month(): locked rows are left untouched, and
    the whole run happens in one transaction.

    Returns a dict: {'work_date', 'processed', 'skipped_not_yet_joined',
    'skipped_locked', 'total_employees'}.
    """
    employees = Employee.objects.filter(pay_frequency=Employee.DAILY)
    if not include_inactive:
        employees = employees.filter(active=True)
    employees = employees.order_by('name')

    locked_employee_ids = set(
        DailyPayrollRun.objects.filter(work_date=work_date, locked=True)
        .values_list('employee_id', flat=True)
    )

    eobi_settings = EOBISettings.get_solo()

    processed = 0
    skipped_not_yet_joined = 0
    skipped_locked = 0

    with transaction.atomic():
        for emp in employees:
            if emp.id in locked_employee_ids:
                skipped_locked += 1
                continue

            result = calculate_daily_pay(emp, work_date, eobi_settings=eobi_settings)
            if result is None:
                skipped_not_yet_joined += 1
                continue

            DailyPayrollRun.objects.update_or_create(
                employee=emp,
                work_date=work_date,
                defaults=dict(
                    rate=result['rate'],
                    advance=result['advance'],
                    loan_installment=result['loan_installment'],
                    eobi=result['eobi'],
                    net_payable=result['net_payable'],
                ),
            )
            processed += 1

    return {
        'work_date': work_date,
        'processed': processed,
        'skipped_not_yet_joined': skipped_not_yet_joined,
        'skipped_locked': skipped_locked,
        'total_employees': employees.count(),
    }
