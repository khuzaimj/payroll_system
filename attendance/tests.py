from datetime import date, time
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db.models import ProtectedError
from django.test import TestCase

from .forms import DailyAttendanceEntryForm
from .models import (
    Advance, Attendance, EOBISettings, Employee, Holiday, Loan,
    OvertimeEntry, PayrollRun, calculate_hours_worked, shift_duration_hours,
)
from .payroll import calculate_days_hours, calculate_pay, round2, run_payroll_for_month


def make_employee(**kwargs):
    defaults = dict(
        name='Test Employee', shift_start=time(9, 0), shift_end=time(17, 0),
        monthly_salary=Decimal('30000'), join_date=date(2025, 1, 1),
    )
    defaults.update(kwargs)
    return Employee.objects.create(**defaults)


class ShiftDurationHoursTests(TestCase):
    def test_normal_shift(self):
        self.assertEqual(shift_duration_hours(time(9, 0), time(17, 0)), Decimal('8.00'))

    def test_overnight_shift_wraps_to_next_day(self):
        self.assertEqual(shift_duration_hours(time(22, 0), time(6, 0)), Decimal('8.00'))

    def test_equal_start_and_end_is_zero_not_24_hours(self):
        # Regression: previously used `<=`, so equal times were treated
        # as a full 24-hour overnight shift instead of a zero-length one.
        self.assertEqual(shift_duration_hours(time(9, 0), time(9, 0)), Decimal('0.00'))


class CalculateHoursWorkedTests(TestCase):
    def test_normal_day(self):
        self.assertEqual(
            calculate_hours_worked(time(9, 0), time(17, 0), Decimal('8.00')), Decimal('8.00')
        )

    def test_missing_clock_time_scores_zero(self):
        self.assertEqual(calculate_hours_worked(None, time(17, 0), Decimal('8.00')), Decimal('0'))
        self.assertEqual(calculate_hours_worked(time(9, 0), None, Decimal('8.00')), Decimal('0'))

    def test_equal_in_and_out_scores_zero_not_24_hours(self):
        # Regression: identical in/out times used to be scored as a full
        # (capped) day rather than 0 -- a data-entry mistake shouldn't be
        # rewarded as a full day worked.
        self.assertEqual(
            calculate_hours_worked(time(9, 0), time(9, 0), Decimal('8.00')), Decimal('0')
        )

    def test_overnight_shift_capped_at_scheduled_hours(self):
        worked = calculate_hours_worked(time(22, 0), time(7, 0), Decimal('8.00'))
        self.assertEqual(worked, Decimal('8.00'))  # 9 actual hours, capped at 8 scheduled


class EmployeeValidationTests(TestCase):
    def test_equal_shift_start_and_end_rejected_by_clean(self):
        emp = Employee(
            name='Bad Shift', shift_start=time(9, 0), shift_end=time(9, 0),
            monthly_salary=Decimal('10000'), join_date=date(2025, 1, 1),
        )
        with self.assertRaises(ValidationError):
            emp.full_clean()

    def test_distinct_shift_times_pass_clean(self):
        emp = Employee(
            name='Good Shift', shift_start=time(9, 0), shift_end=time(17, 0),
            monthly_salary=Decimal('10000'), join_date=date(2025, 1, 1),
        )
        emp.full_clean()  # should not raise


class OnDeleteProtectTests(TestCase):
    """
    Employee's dependents must use on_delete=PROTECT, not CASCADE --
    deleting an Employee with payroll history should fail loudly, not
    silently wipe their attendance/advances/loans/overtime/payroll runs.
    """

    def test_deleting_employee_with_attendance_is_protected(self):
        emp = make_employee()
        Attendance.objects.create(employee=emp, work_date=date(2025, 1, 2),
                                   actual_in=time(9, 0), actual_out=time(17, 0))
        with self.assertRaises(ProtectedError):
            emp.delete()

    def test_deleting_employee_with_advance_is_protected(self):
        emp = make_employee()
        Advance.objects.create(employee=emp, date_given=date(2025, 1, 5), amount=Decimal('500'))
        with self.assertRaises(ProtectedError):
            emp.delete()

    def test_deleting_employee_with_loan_is_protected(self):
        emp = make_employee()
        Loan.objects.create(employee=emp, date_given=date(2025, 1, 5), amount=Decimal('500'))
        with self.assertRaises(ProtectedError):
            emp.delete()

    def test_deleting_employee_with_overtime_entry_is_protected(self):
        emp = make_employee()
        OvertimeEntry.objects.create(employee=emp, month_year='2025-01', hours=Decimal('5'))
        with self.assertRaises(ProtectedError):
            emp.delete()

    def test_deleting_employee_with_payroll_run_is_protected(self):
        emp = make_employee()
        PayrollRun.objects.create(
            employee=emp, month_year='2025-01', rate=Decimal('30000'),
            days=Decimal('30'), hours=Decimal('0'), rate_per_day=Decimal('1000'),
            rate_per_hour=Decimal('125'), amount=Decimal('30000'), advance=Decimal('0'),
            loan_installment=Decimal('0'), eobi=Decimal('0'), net_payable=Decimal('30000'),
        )
        with self.assertRaises(ProtectedError):
            emp.delete()

    def test_employee_with_no_history_can_still_be_deleted(self):
        emp = make_employee()
        emp.delete()  # should not raise
        self.assertFalse(Employee.objects.filter(pk=emp.pk).exists())


class EOBISingletonTests(TestCase):
    def test_get_solo_returns_same_row_every_time(self):
        first = EOBISettings.get_solo()
        second = EOBISettings.get_solo()
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(EOBISettings.objects.count(), 1)


class SundayDoublePayTests(TestCase):
    """
    A day that already has recorded worked hours must never also be
    credited as an automatic free day (Sunday/Holiday) on top -- that
    would double-pay that day.
    """

    def test_worked_sunday_is_not_also_credited_as_free(self):
        emp = make_employee(join_date=date(2025, 1, 1))
        # January 2025: Sundays are the 5th, 12th, 19th, 26th.
        sunday = date(2025, 1, 5)
        Attendance.objects.create(
            employee=emp, work_date=sunday, actual_in=time(9, 0), actual_out=time(17, 0),
        )
        days, hours = calculate_days_hours(emp, date(2025, 1, 1), date(2025, 1, 5))
        # Jan 1-4 are Wed-Sat (no attendance -> 4 absences, and the 4th
        # being a Saturday absence forfeits the 5th's free-Sunday credit
        # anyway) plus the worked Sunday itself = exactly 1 day, 0 hours,
        # not 2 days (1 worked + 1 "free").
        self.assertEqual(days, Decimal('1'))
        self.assertEqual(hours, Decimal('0.00'))

    def test_unworked_sunday_still_gets_free_credit(self):
        emp = make_employee(join_date=date(2025, 1, 1))
        # A full clean first week: Wed 1 - Sat 4 all worked, Sunday 5 off.
        for day in range(1, 5):
            Attendance.objects.create(
                employee=emp, work_date=date(2025, 1, day),
                actual_in=time(9, 0), actual_out=time(17, 0),
            )
        days, hours = calculate_days_hours(emp, date(2025, 1, 1), date(2025, 1, 5))
        # 4 worked days + 1 free Sunday (not forfeited: 0 absences that week).
        self.assertEqual(days, Decimal('5'))
        self.assertEqual(hours, Decimal('0.00'))

    def test_worked_holiday_is_not_also_credited_as_free(self):
        emp = make_employee(join_date=date(2025, 1, 1))
        holiday_date = date(2025, 1, 2)
        Holiday.objects.create(date=holiday_date, label='Test Holiday')
        Attendance.objects.create(
            employee=emp, work_date=holiday_date, actual_in=time(9, 0), actual_out=time(17, 0),
        )
        days, hours = calculate_days_hours(emp, holiday_date, holiday_date)
        self.assertEqual(days, Decimal('1'))
        self.assertEqual(hours, Decimal('0.00'))


class PayrollRunLockingTests(TestCase):
    def test_locked_run_is_not_recalculated(self):
        emp = make_employee(monthly_salary=Decimal('31000'), join_date=date(2025, 1, 1))
        for day in range(1, 32):
            Attendance.objects.create(
                employee=emp, work_date=date(2025, 1, day),
                actual_in=time(9, 0), actual_out=time(17, 0),
            )
        result = run_payroll_for_month('2025-01')
        self.assertEqual(result['processed'], 1)
        self.assertEqual(result['skipped_locked'], 0)

        run = PayrollRun.objects.get(employee=emp, month_year='2025-01')
        run.locked = True
        run.save()
        original_amount = run.amount

        # Change something that would change the payroll figure, then
        # re-run: the locked row must be left untouched.
        Advance.objects.create(employee=emp, date_given=date(2025, 1, 10), amount=Decimal('5000'))
        result2 = run_payroll_for_month('2025-01')
        self.assertEqual(result2['processed'], 0)
        self.assertEqual(result2['skipped_locked'], 1)

        run.refresh_from_db()
        self.assertEqual(run.amount, original_amount)
        self.assertEqual(run.advance, Decimal('0.00'))  # unchanged, still ignoring the new Advance

    def test_unlocked_run_is_recalculated(self):
        emp = make_employee(monthly_salary=Decimal('31000'), join_date=date(2025, 1, 1))
        run_payroll_for_month('2025-01')
        Advance.objects.create(employee=emp, date_given=date(2025, 1, 10), amount=Decimal('5000'))
        result = run_payroll_for_month('2025-01')
        self.assertEqual(result['processed'], 1)
        run = PayrollRun.objects.get(employee=emp, month_year='2025-01')
        self.assertEqual(run.advance, Decimal('5000.00'))


class DailyAttendanceEntryFormTests(TestCase):
    def test_equal_in_and_out_times_flagged_as_error(self):
        form = DailyAttendanceEntryForm(data={
            'employee_id': '1', 'actual_in': '09:00', 'actual_out': '09:00',
        })
        self.assertFalse(form.is_valid())
        self.assertIn('actual_out', form.errors)

    def test_out_before_in_flagged_as_error(self):
        form = DailyAttendanceEntryForm(data={
            'employee_id': '1', 'actual_in': '09:00', 'actual_out': '08:00',
        })
        self.assertFalse(form.is_valid())
        self.assertIn('actual_out', form.errors)

    def test_normal_times_are_valid(self):
        form = DailyAttendanceEntryForm(data={
            'employee_id': '1', 'actual_in': '09:00', 'actual_out': '17:00',
        })
        self.assertTrue(form.is_valid())


class CalculatePayRegressionTests(TestCase):
    """End-to-end sanity check that the query-batching refactor didn't
    change calculate_pay()'s output for a realistic month."""

    def test_full_month_worked_matches_expected_amount(self):
        emp = make_employee(monthly_salary=Decimal('31000'), join_date=date(2025, 1, 1))
        for day in range(1, 32):
            d = date(2025, 1, day)
            if d.weekday() == 6:
                continue
            Attendance.objects.create(
                employee=emp, work_date=d, actual_in=time(9, 0), actual_out=time(17, 0),
            )
        result = calculate_pay(emp, '2025-01')
        # 31 calendar days, all present: worked weekdays/Saturdays + free
        # Sundays (none forfeited, since nothing is ever absent) = 31 days.
        self.assertEqual(result['days'], Decimal('31'))
        self.assertEqual(result['hours'], Decimal('0.00'))
        self.assertEqual(result['amount'], Decimal('31000.00'))
        self.assertEqual(result['net_payable'], Decimal('31000.00'))

    def test_leftover_hours_priced_by_employees_own_shift_length(self):
        # Regression: leftover hours used to always be valued at a flat
        # rate/8, regardless of the employee's actual shift length. A
        # 12-hour-shift employee's leftover hours must now be valued at
        # rate_per_day/12, not rate_per_day/8.
        emp = make_employee(
            shift_start=time(8, 0), shift_end=time(20, 0),  # 12-hour shift
            monthly_salary=Decimal('30000'), join_date=date(2025, 1, 1),
        )
        # Jan 1, 2025 is a Wednesday -- no Sunday/Holiday free-day credit
        # in play, so total_days/hours come purely from this one entry.
        Attendance.objects.create(
            employee=emp, work_date=date(2025, 1, 1),
            actual_in=time(8, 0), actual_out=time(16, 0),  # 8 worked hours, under the 12h cap
        )
        result = calculate_pay(emp, '2025-01')
        self.assertEqual(result['days'], Decimal('0'))
        self.assertEqual(result['hours'], Decimal('8.00'))

        rate_per_day_exact = Decimal('30000') / Decimal('31')
        rate_per_hour_exact = rate_per_day_exact / Decimal('12')
        wrong_flat_8_rate_exact = rate_per_day_exact / Decimal('8')

        self.assertEqual(result['rate_per_hour'], round2(rate_per_hour_exact))
        self.assertNotEqual(result['rate_per_hour'], round2(wrong_flat_8_rate_exact))
        # amount is computed from the *unrounded* rate (documented rounding
        # rule -- round only the final figure, not an intermediate one).
        self.assertEqual(result['amount'], round2(rate_per_hour_exact * Decimal('8.00')))
