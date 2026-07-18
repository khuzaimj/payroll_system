from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import IntegrityError, models


def _hours_between(start_dt, end_dt):
    """
    Exact (Decimal, no float) duration in hours between two naive
    datetimes, rounded to 2 dp. Used by both shift_duration_hours() and
    calculate_hours_worked() so the same rounding rule (and the same
    avoidance of float arithmetic) applies to both scheduled and actual
    clock times.
    """
    delta = end_dt - start_dt
    total_seconds = Decimal(delta.days * 86400 + delta.seconds)
    if delta.microseconds:
        total_seconds += Decimal(delta.microseconds) / Decimal(1_000_000)
    hours = total_seconds / Decimal(3600)
    return hours.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def shift_duration_hours(shift_start, shift_end):
    """Length of a shift in hours, given its scheduled start/end times.

    If shift_end is strictly earlier on the clock than shift_start, the
    shift is assumed to run past midnight (the Phase 0.3 default:
    overnight shifts are attributed to the date they *started* on), so
    24h is added. shift_start == shift_end is treated as a zero-length
    (i.e. invalid/unset) shift, not a 24-hour one — Employee.clean()
    rejects this combination outright so it should never reach here via
    the admin, but this function stays defensive for any other caller.
    """
    start_dt = datetime.combine(date.min, shift_start)
    end_dt = datetime.combine(date.min, shift_end)
    if end_dt < start_dt:
        end_dt += timedelta(days=1)
    return _hours_between(start_dt, end_dt)


def calculate_hours_worked(actual_in, actual_out, scheduled_hours):
    """Step 4.1: hours worked for one day, per the Phase 0.1 scoring rule.

    Proportional model (the plan's recommended default): hours actually
    present, capped at that day's scheduled hours so extra time doesn't
    earn overtime credit (Phase 0.3 default — no overtime). A day that
    crosses midnight (actual_out earlier on the clock than actual_in) is
    treated the same way shifts are: assumed to run into the next day.
    Either clock time missing scores 0 — an incomplete day isn't credited
    until both times are entered.

    actual_in == actual_out scores 0, not a full 24 hours — identical
    in/out times overwhelmingly mean a data-entry mistake (e.g. an
    out-time that was never actually updated) rather than a genuine
    24-hour shift, and should never be silently rewarded as a full day.
    DailyAttendanceEntryForm also flags this combination as an error at
    entry time; this is the defensive fallback for any other entry path
    (e.g. the admin's own attendance grid).
    """
    if not actual_in or not actual_out:
        return Decimal('0')
    if actual_in == actual_out:
        return Decimal('0')
    start_dt = datetime.combine(date.min, actual_in)
    end_dt = datetime.combine(date.min, actual_out)
    if end_dt < start_dt:
        end_dt += timedelta(days=1)
    worked = _hours_between(start_dt, end_dt)
    if scheduled_hours is not None:
        worked = min(worked, scheduled_hours)
    return worked


class Branch(models.Model):
    """
    A branch/location, e.g. "Anarkali Branch" or "Saggian Branch".
    Employees belong to exactly one Branch (simple FK below, not a
    many-to-many).

    Nullable on Employee for now so this migrates in cleanly against
    existing data; the regular-payroll report layer needs every
    employee assigned to a Branch to group correctly.
    """

    name = models.CharField(max_length=200, unique=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'Branch'
        verbose_name_plural = 'Branches'

    def __str__(self):
        return self.name


class Employee(models.Model):
    """
    The source of truth for "what was this person supposed to do."

    shift_start/shift_end define the scheduled shift used to compute
    scheduled_hours on each Attendance row (Phase 3.4) and, eventually,
    hours_worked in the payroll calc (Phase 4).
    """

    PERMANENT = 'permanent'
    CASUAL = 'casual'
    EMPLOYMENT_TYPE_CHOICES = [
        (PERMANENT, 'Permanent'),
        (CASUAL, 'Casual/Temporary'),
    ]

    MONTHLY = 'monthly'
    WEEKLY = 'weekly'
    DAILY = 'daily'
    PAY_FREQUENCY_CHOICES = [
        (MONTHLY, 'Monthly'),
        (WEEKLY, 'Weekly'),
        (DAILY, 'Daily'),
    ]

    name = models.CharField(max_length=200)
    job_title = models.CharField(
        max_length=200, blank=True,
        help_text="Free-text job title, e.g. \"Cashier\" or \"Branch Manager\". Optional.",
    )
    branch = models.ForeignKey(
        Branch, on_delete=models.PROTECT, related_name='employees',
        null=True, blank=True,
        help_text="Which branch this employee belongs to.",
    )
    pay_frequency = models.CharField(
        max_length=10, choices=PAY_FREQUENCY_CHOICES, default=MONTHLY,
        help_text="How this employee is paid. Monthly employees are paid through the "
                  "regular monthly 'Run Payroll' (days/hours split against monthly_salary). "
                  "Weekly and Daily employees are paid through their own separate payroll "
                  "runs, using weekly_rate/daily_rate directly -- no days/hours split, no "
                  "conversion between rates.",
    )
    employment_type = models.CharField(
        max_length=10, choices=EMPLOYMENT_TYPE_CHOICES, default=CASUAL,
        help_text="Confirmed against June_2026.xlsx to drive only two things: "
                  "the EOBI default (see EOBISettings/eobi_override) and which "
                  "report subtotal group this employee falls into. Nothing else "
                  "is tied to this field -- don't add leave/provident-fund/"
                  "notice-period logic here unless asked later.",
    )
    eobi_override = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(0)],
        help_text="Per-employee EOBI override. Leave blank to use the "
                  "employment-type default (EOBISettings.default_amount for "
                  "Permanent, 0 for Casual/Temporary).",
    )
    shift_start = models.TimeField(
        help_text="Scheduled shift start time, e.g. 09:00."
    )
    shift_end = models.TimeField(
        help_text="Scheduled shift end time, e.g. 17:00. "
                   "For overnight shifts this will be earlier in the clock than shift_start "
                   "(Phase 0.3 decides how that's handled)."
    )
    monthly_salary = models.DecimalField(
        max_digits=10, decimal_places=2,
        null=True, blank=True,
        validators=[MinValueValidator(0)],
        help_text="Required when pay_frequency is Monthly. Used as-is by the regular "
                  "monthly payroll run (days/hours split) -- see calculate_pay().",
    )
    weekly_rate = models.DecimalField(
        max_digits=10, decimal_places=2,
        null=True, blank=True,
        validators=[MinValueValidator(0)],
        help_text="Required when pay_frequency is Weekly. Paid as-is per weekly payroll "
                  "run -- no conversion from/to any other rate.",
    )
    daily_rate = models.DecimalField(
        max_digits=10, decimal_places=2,
        null=True, blank=True,
        validators=[MinValueValidator(0)],
        help_text="Required when pay_frequency is Daily. Paid as-is per daily payroll "
                  "run -- no conversion from/to any other rate.",
    )
    join_date = models.DateField(
        help_text="Used in Phase 4.3 so mid-month joiners aren't penalized for days before they joined."
    )
    active = models.BooleanField(
        default=True,
        help_text="Set to False when someone leaves — don't delete, to preserve payroll history.",
    )

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        if self.shift_start is not None and self.shift_end is not None and self.shift_start == self.shift_end:
            raise ValidationError({
                'shift_end': "Shift end can't be the same as shift start "
                             "(that's a zero-length shift, not a 24-hour one) "
                             "-- pick a distinct end time.",
            })

        # Each pay_frequency has exactly one rate field that applies to it;
        # the other two rate fields are irrelevant for this employee and
        # left blank. No conversion happens between rates -- each is
        # entered directly, so the field matching pay_frequency must be
        # filled in.
        rate_field_by_frequency = {
            self.MONTHLY: 'monthly_salary',
            self.WEEKLY: 'weekly_rate',
            self.DAILY: 'daily_rate',
        }
        required_field = rate_field_by_frequency.get(self.pay_frequency)
        if required_field and getattr(self, required_field) is None:
            raise ValidationError({
                required_field: f"Required when pay frequency is "
                                 f"\"{self.get_pay_frequency_display()}\".",
            })

    @property
    def current_rate(self):
        """The rate that applies to this employee's pay_frequency, as-is
        (no conversion): monthly_salary, weekly_rate, or daily_rate."""
        return {
            self.MONTHLY: self.monthly_salary,
            self.WEEKLY: self.weekly_rate,
            self.DAILY: self.daily_rate,
        }.get(self.pay_frequency)


class Attendance(models.Model):
    """
    One row per employee per day — the digital version of the paper sheet.

    scheduled_hours and hours_worked are stored (not recomputed on the fly)
    so a day's numbers don't silently drift if shift times change later.
    """

    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name='attendance_records')
    work_date = models.DateField()
    actual_in = models.TimeField(null=True, blank=True)
    actual_out = models.TimeField(null=True, blank=True)
    scheduled_hours = models.DecimalField(
        max_digits=4, decimal_places=2,
        blank=True,
        validators=[MinValueValidator(0)],
        help_text="Auto-filled from the employee's shift length on save (Phase 3.4) — leave blank.",
    )
    hours_worked = models.DecimalField(
        max_digits=4, decimal_places=2, default=0,
        validators=[MinValueValidator(0)],
        help_text="Computed from actual_in/actual_out per the Phase 0.1 scoring rule (Phase 4.1).",
    )

    class Meta:
        unique_together = ('employee', 'work_date')
        ordering = ['-work_date', 'employee']
        indexes = [
            models.Index(fields=['work_date']),
            models.Index(fields=['employee', 'work_date']),
        ]

    def __str__(self):
        return f"{self.employee} — {self.work_date}"

    def save(self, *args, **kwargs):
        # Step 3.4: auto-fill scheduled_hours from the employee's shift
        # length instead of requiring the data-entry person to look it up
        # or calculate it themselves. Only fills it in when it's not
        # already set, so it's never silently overwritten later if shift
        # times change after the fact.
        if self.scheduled_hours is None:
            self.scheduled_hours = shift_duration_hours(
                self.employee.shift_start, self.employee.shift_end
            )
        # Step 4.1: hours_worked is fully derived from actual_in/actual_out
        # (plus this day's scheduled_hours, for the overtime cap), so it's
        # always recomputed on save rather than only filled in once — it
        # should never drift from what the clock times actually say.
        self.hours_worked = calculate_hours_worked(
            self.actual_in, self.actual_out, self.scheduled_hours
        )
        super().save(*args, **kwargs)


class Advance(models.Model):
    """A salary advance, subtracted from the employee's pay in Phase 4."""

    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name='advances')
    date_given = models.DateField()
    amount = models.DecimalField(
        max_digits=10, decimal_places=2,
        validators=[MinValueValidator(0)],
    )
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ['-date_given']

    def __str__(self):
        return f"{self.employee} — {self.amount} on {self.date_given}"


class Loan(models.Model):
    """
    A loan installment deduction -- same shape as Advance (a flat,
    manually entered amount; no principal/term/auto-decrementing ledger,
    which was considered and explicitly rejected as overkill). In
    practice one row is entered per employee per month (the "monthly
    installment"), and -- exactly like Advance -- any rows dated within
    a payroll period are summed for that period, so multiple entries in
    one month combine rather than needing special-casing.
    """

    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name='loans')
    date_given = models.DateField(
        help_text="Date this installment applies to -- matched to a payroll "
                  "period the same way Advance.date_given is."
    )
    amount = models.DecimalField(
        max_digits=10, decimal_places=2,
        validators=[MinValueValidator(0)],
    )
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ['-date_given']

    def __str__(self):
        return f"{self.employee} — {self.amount} on {self.date_given}"


class EOBISettings(models.Model):
    """
    Company-wide EOBI default, singleton row (always pk=1) so it's
    editable from the admin UI without a code deploy -- important
    because this is a packaged desktop app with no deploy story.
    Applies to Permanent employees only; Casual/Temporary employees
    default to 0. Overridable per employee via Employee.eobi_override.
    """

    default_amount = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal('370.00'),
        validators=[MinValueValidator(0)],
        help_text="Default monthly EOBI deduction for Permanent employees "
                  "(confirmed ≈ Rs. 370/month in the sample). Casual/Temporary "
                  "employees default to 0 unless individually overridden.",
    )

    class Meta:
        verbose_name = "EOBI Settings"
        verbose_name_plural = "EOBI Settings"

    def save(self, *args, **kwargs):
        self.pk = 1  # Enforce singleton -- there is only ever one row.
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        pass  # Prevent deleting the singleton row.

    @classmethod
    def get_solo(cls):
        try:
            obj, _ = cls.objects.get_or_create(pk=1)
        except IntegrityError:
            # Another concurrent request created pk=1 between our SELECT
            # and INSERT -- that's fine, just fetch the row it created.
            obj = cls.objects.get(pk=1)
        return obj

    def __str__(self):
        return "EOBI Settings"


class Holiday(models.Model):
    """
    A company-wide public holiday -- same for every Branch (confirmed, no
    per-branch variation). Every Sunday is always off regardless of this
    table (no employee ever clocks in on Sunday); a date listed here is
    an *additional* free day, auto-credited the same way, regardless of
    attendance.
    """

    date = models.DateField(unique=True)
    label = models.CharField(max_length=200)

    class Meta:
        ordering = ['date']

    def __str__(self):
        return f"{self.label} ({self.date})"


class OvertimeEntry(models.Model):
    """
    Overtime hours for one employee for one month.

    Overtime isn't derived from Attendance — it's reported and entered
    separately (one total for the month, matching how it's always been
    tracked on paper) and paid out on its own slip at a premium rate,
    rather than folded into the regular payroll.
    """

    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name='overtime_entries')
    month_year = models.CharField(max_length=7, help_text='Format: "2026-07".')
    hours = models.DecimalField(
        max_digits=6, decimal_places=2, default=0,
        validators=[MinValueValidator(0)],
        help_text="Total overtime hours for the month (raw hours, before the multiplier).",
    )
    note = models.CharField(
        max_length=255, blank=True,
        help_text='Optional note, e.g. "12hrs adjusted against absence."',
    )

    class Meta:
        unique_together = ('employee', 'month_year')
        ordering = ['-month_year', 'employee']

    def __str__(self):
        return f"{self.employee} — {self.month_year} overtime"


class PayrollRun(models.Model):
    """
    The stored, final result of calculate_pay() for one employee
    for one month -- the June_2026.xlsx-style calculation (days/hours +
    Advance/Loan/EOBI deductions). Generated by a management command or
    the in-app "Run Payroll" button, never hand-entered.
    """

    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name='payroll_runs')
    month_year = models.CharField(max_length=7, help_text='Format: "2026-07".')
    rate = models.DecimalField(
        max_digits=10, decimal_places=2,
        help_text="Employee's monthly salary as of this run (stored, not looked up "
                  "live, for the same reason as the other figures here).",
    )
    days = models.DecimalField(max_digits=6, decimal_places=2)
    hours = models.DecimalField(max_digits=6, decimal_places=2)
    rate_per_day = models.DecimalField(max_digits=10, decimal_places=2)
    rate_per_hour = models.DecimalField(max_digits=10, decimal_places=2)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    advance = models.DecimalField(max_digits=10, decimal_places=2)
    loan_installment = models.DecimalField(max_digits=10, decimal_places=2)
    eobi = models.DecimalField(max_digits=10, decimal_places=2)
    net_payable = models.DecimalField(
        max_digits=10, decimal_places=2,
        help_text="Can be negative for an over-advanced employee -- accepted, not an error.",
    )
    locked = models.BooleanField(
        default=False,
        help_text="Once a month's payroll has been paid out, lock it here (via the Payroll Runs "
                  "list) so a later re-run of 'Run Payroll' for this month leaves it untouched "
                  "instead of silently recalculating and overwriting an already-paid figure.",
    )

    class Meta:
        unique_together = ('employee', 'month_year')
        ordering = ['-month_year', 'employee']

    def __str__(self):
        return f"{self.employee} — {self.month_year}"


class WeeklyPayrollRun(models.Model):
    """
    The stored result of calculate_weekly_pay() for one Weekly-paid
    employee for one week -- a separate cadence/run from the monthly
    PayrollRun above. No days/hours split: weekly_rate is paid as-is,
    minus Advance/Loan/EOBI given during that week.
    """

    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name='weekly_payroll_runs')
    week_start = models.DateField(help_text="First day (Monday) of the paid week.")
    week_end = models.DateField(help_text="Last day (Sunday) of the paid week.")
    rate = models.DecimalField(
        max_digits=10, decimal_places=2,
        help_text="Employee's weekly_rate as of this run (stored, not looked up live).",
    )
    advance = models.DecimalField(max_digits=10, decimal_places=2)
    loan_installment = models.DecimalField(max_digits=10, decimal_places=2)
    eobi = models.DecimalField(max_digits=10, decimal_places=2)
    net_payable = models.DecimalField(
        max_digits=10, decimal_places=2,
        help_text="Can be negative for an over-advanced employee -- accepted, not an error.",
    )
    locked = models.BooleanField(
        default=False,
        help_text="Once a week's payroll has been paid out, lock it here so a later "
                  "re-run leaves it untouched instead of silently recalculating.",
    )

    class Meta:
        unique_together = ('employee', 'week_start')
        ordering = ['-week_start', 'employee']

    def __str__(self):
        return f"{self.employee} — week of {self.week_start}"


class DailyPayrollRun(models.Model):
    """
    The stored result of calculate_daily_pay() for one Daily-paid
    employee for one day -- a separate cadence/run from the monthly
    PayrollRun above. No days/hours split: daily_rate is paid as-is,
    minus Advance/Loan/EOBI given on that day.
    """

    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name='daily_payroll_runs')
    work_date = models.DateField(help_text="The paid day.")
    rate = models.DecimalField(
        max_digits=10, decimal_places=2,
        help_text="Employee's daily_rate as of this run (stored, not looked up live).",
    )
    advance = models.DecimalField(max_digits=10, decimal_places=2)
    loan_installment = models.DecimalField(max_digits=10, decimal_places=2)
    eobi = models.DecimalField(max_digits=10, decimal_places=2)
    net_payable = models.DecimalField(
        max_digits=10, decimal_places=2,
        help_text="Can be negative for an over-advanced employee -- accepted, not an error.",
    )
    locked = models.BooleanField(
        default=False,
        help_text="Once a day's payroll has been paid out, lock it here so a later "
                  "re-run leaves it untouched instead of silently recalculating.",
    )

    class Meta:
        unique_together = ('employee', 'work_date')
        ordering = ['-work_date', 'employee']

    def __str__(self):
        return f"{self.employee} — {self.work_date}"
