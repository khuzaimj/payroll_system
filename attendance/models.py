from datetime import date, datetime, timedelta
from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models


def shift_duration_hours(shift_start, shift_end):
    """Length of a shift in hours, given its scheduled start/end times.

    If shift_end is earlier on the clock than shift_start, the shift is
    assumed to run past midnight (the Phase 0.3 default: overnight shifts
    are attributed to the date they *started* on), so 24h is added.
    """
    start_dt = datetime.combine(date.min, shift_start)
    end_dt = datetime.combine(date.min, shift_end)
    if end_dt <= start_dt:
        end_dt += timedelta(days=1)
    hours = round((end_dt - start_dt).total_seconds() / 3600, 2)
    return Decimal(str(hours))


def calculate_hours_worked(actual_in, actual_out, scheduled_hours):
    """Step 4.1: hours worked for one day, per the Phase 0.1 scoring rule.

    Proportional model (the plan's recommended default): hours actually
    present, capped at that day's scheduled hours so extra time doesn't
    earn overtime credit (Phase 0.3 default — no overtime). A day that
    crosses midnight (actual_out earlier on the clock than actual_in) is
    treated the same way shifts are: assumed to run into the next day.
    Either clock time missing scores 0 — an incomplete day isn't credited
    until both times are entered.
    """
    if not actual_in or not actual_out:
        return Decimal('0')
    start_dt = datetime.combine(date.min, actual_in)
    end_dt = datetime.combine(date.min, actual_out)
    if end_dt <= start_dt:
        end_dt += timedelta(days=1)
    worked = Decimal(str(round((end_dt - start_dt).total_seconds() / 3600, 2)))
    if scheduled_hours is not None:
        worked = min(worked, scheduled_hours)
    return worked


class Employee(models.Model):
    """
    The source of truth for "what was this person supposed to do."

    shift_start/shift_end define the scheduled shift used to compute
    scheduled_hours on each Attendance row (Phase 3.4) and, eventually,
    hours_worked in the payroll calc (Phase 4).
    """

    name = models.CharField(max_length=200)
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
        validators=[MinValueValidator(0)],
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


class Attendance(models.Model):
    """
    One row per employee per day — the digital version of the paper sheet.

    scheduled_hours and hours_worked are stored (not recomputed on the fly)
    so a day's numbers don't silently drift if shift times change later.
    """

    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name='attendance_records')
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

    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name='advances')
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


class PayrollRun(models.Model):
    """
    The final, calculated result for one employee for one month.

    Generated by the Phase 4 management command — never hand-entered.
    Storing the result (rather than recalculating on the fly) means a
    payslip won't silently change if someone edits old attendance data later.
    """

    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name='payroll_runs')
    month_year = models.CharField(max_length=7, help_text='Format: "2026-07".')
    total_scheduled_hours = models.DecimalField(max_digits=6, decimal_places=2)
    total_worked_hours = models.DecimalField(max_digits=6, decimal_places=2)
    attendance_pct = models.DecimalField(max_digits=5, decimal_places=2)
    gross_salary = models.DecimalField(max_digits=10, decimal_places=2)
    total_advances = models.DecimalField(max_digits=10, decimal_places=2)
    net_salary = models.DecimalField(max_digits=10, decimal_places=2)

    class Meta:
        unique_together = ('employee', 'month_year')
        ordering = ['-month_year', 'employee']

    def __str__(self):
        return f"{self.employee} — {self.month_year}"
