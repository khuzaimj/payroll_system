import calendar
import io
from datetime import date as date_cls
from datetime import datetime, timedelta
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth import get_user_model
from django.contrib.auth import login as auth_login
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from xhtml2pdf import pisa

from .forms import DailyAttendanceEntryFormSet
from .models import Attendance, Employee, OvertimeEntry, PayrollRun
from .payroll import (
    InvalidMonthYear, calculate_overtime_pay, run_daily_payroll_for_day,
    run_payroll_for_month, run_weekly_payroll_for_week,
)

User = get_user_model()


def _parse_date(value):
    if not value:
        return None
    try:
        return datetime.strptime(value, '%Y-%m-%d').date()
    except ValueError:
        return None


def _valid_month_year(value):
    """Return value if it looks like 'YYYY-MM', else None."""
    if not value:
        return None
    parts = value.split('-')
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        return None
    year, month = int(parts[0]), int(parts[1])
    if not (1 <= month <= 12):
        return None
    return f"{year:04d}-{month:02d}"


@staff_member_required
def daily_entry(request):
    """
    Step 3.5: a single page listing all active employees with in/out
    fields for one chosen day (defaults to today), submitted in one
    batch -- faster than opening 70 individual admin rows.
    """
    if request.method == 'POST':
        entry_date = _parse_date(request.POST.get('entry_date')) or date_cls.today()
        formset = DailyAttendanceEntryFormSet(request.POST)
        employees = list(Employee.objects.filter(active=True).order_by('name'))

        if formset.is_valid():
            saved, cleared = 0, 0
            with transaction.atomic():
                for form in formset:
                    employee_id = form.cleaned_data.get('employee_id')
                    if employee_id is None:
                        continue
                    actual_in = form.cleaned_data.get('actual_in')
                    actual_out = form.cleaned_data.get('actual_out')

                    if actual_in or actual_out:
                        Attendance.objects.update_or_create(
                            employee_id=employee_id,
                            work_date=entry_date,
                            defaults={'actual_in': actual_in, 'actual_out': actual_out},
                        )
                        saved += 1
                    else:
                        deleted, _ = Attendance.objects.filter(
                            employee_id=employee_id, work_date=entry_date,
                        ).delete()
                        if deleted:
                            cleared += 1

            summary = f"Saved attendance for {saved} employee(s) on {entry_date}."
            if cleared:
                summary += f" Cleared {cleared} existing entr{'y' if cleared == 1 else 'ies'}."
            messages.success(request, summary)
            return redirect(f"{reverse('daily_entry')}?date={entry_date.isoformat()}")

        rows = list(zip(employees, formset.forms))
    else:
        entry_date = _parse_date(request.GET.get('date')) or date_cls.today()
        employees = list(Employee.objects.filter(active=True).order_by('name'))
        existing = {
            a.employee_id: a
            for a in Attendance.objects.filter(work_date=entry_date, employee__in=employees)
        }
        initial = [
            {
                'employee_id': emp.id,
                'actual_in': existing[emp.id].actual_in if emp.id in existing else None,
                'actual_out': existing[emp.id].actual_out if emp.id in existing else None,
            }
            for emp in employees
        ]
        formset = DailyAttendanceEntryFormSet(initial=initial)
        rows = list(zip(employees, formset.forms))

    context = {
        'entry_date': entry_date,
        'rows': rows,
        'formset': formset,
        'employee_count': len(employees),
    }
    return render(request, 'attendance/daily_entry.html', context)





@staff_member_required
def overtime_summary(request):
    """
    Every employee's overtime for one chosen month, at a glance, with
    links through to a printable overtime slip.
    """
    month_year = _valid_month_year(request.GET.get('month')) or date_cls.today().strftime('%Y-%m')
    entries = list(
        OvertimeEntry.objects.filter(month_year=month_year)
        .select_related('employee')
        .order_by('employee__name')
    )
    rows = [{'entry': entry, 'calc': calculate_overtime_pay(entry.employee, entry.month_year, entry.hours)}
            for entry in entries]
    total_pay = sum((row['calc']['overtime_pay'] for row in rows), Decimal('0'))
    context = {
        'month_year': month_year,
        'rows': rows,
        'row_count': len(rows),
        'total_pay': total_pay,
    }
    return render(request, 'attendance/overtime_summary.html', context)


@staff_member_required
def overtime_slip_pdf(request, entry_id):
    """A printable/downloadable overtime slip for one OvertimeEntry."""
    entry = get_object_or_404(OvertimeEntry.objects.select_related('employee'), pk=entry_id)
    calc = calculate_overtime_pay(entry.employee, entry.month_year, entry.hours)
    html = render_to_string('attendance/overtime_slip.html', {'entry': entry, 'calc': calc})

    pdf_buffer = io.BytesIO()
    result = pisa.CreatePDF(src=html, dest=pdf_buffer)
    if result.err:
        return HttpResponse('Could not generate overtime slip PDF.', status=500)

    safe_name = entry.employee.name.replace(' ', '_')
    filename = f"overtime_{safe_name}_{entry.month_year}.pdf"
    response = HttpResponse(pdf_buffer.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


_GROUP_ORDER = {Employee.CASUAL: 0, Employee.PERMANENT: 1}
_ZERO_MONEY_KEYS = ('amount', 'advance', 'loan_installment', 'eobi', 'net_payable')


def _zero_money_totals():
    return {key: Decimal('0') for key in _ZERO_MONEY_KEYS}


def _add_run_to_totals(totals, run):
    totals['amount'] += run.amount
    totals['advance'] += run.advance
    totals['loan_installment'] += run.loan_installment
    totals['eobi'] += run.eobi
    totals['net_payable'] += run.net_payable


@staff_member_required
def payroll_summary(request):
    """
    Every employee's payroll for one chosen month, grouped by Branch,
    then by Casual/Temporary vs Permanent within each Branch, each
    sub-group subtotaled.
    """
    month_year = _valid_month_year(request.GET.get('month')) or date_cls.today().strftime('%Y-%m')
    runs = list(
        PayrollRun.objects.filter(month_year=month_year)
        .select_related('employee', 'employee__branch')
        .order_by('employee__name')
    )

    branches_by_key = {}
    branch_order = []
    for run in runs:
        branch = run.employee.branch
        branch_key = branch.id if branch else None
        if branch_key not in branches_by_key:
            branches_by_key[branch_key] = {
                'name': branch.name if branch else 'No Branch Assigned',
                'groups_by_type': {},
                'general_total': _zero_money_totals(),
            }
            branch_order.append(branch_key)
        branch_entry = branches_by_key[branch_key]

        emp_type = run.employee.employment_type
        if emp_type not in branch_entry['groups_by_type']:
            branch_entry['groups_by_type'][emp_type] = {
                'label': dict(Employee.EMPLOYMENT_TYPE_CHOICES).get(emp_type, emp_type),
                'type_key': emp_type,
                'runs': [],
                'subtotal': _zero_money_totals(),
            }
        group = branch_entry['groups_by_type'][emp_type]
        group['runs'].append(run)
        _add_run_to_totals(group['subtotal'], run)
        _add_run_to_totals(branch_entry['general_total'], run)

    branches = []
    for branch_key in branch_order:
        branch_entry = branches_by_key[branch_key]
        branch_entry['groups'] = sorted(
            branch_entry['groups_by_type'].values(),
            key=lambda g: _GROUP_ORDER.get(g['type_key'], 99),
        )
        del branch_entry['groups_by_type']
        branches.append(branch_entry)

    total_net = sum((r.net_payable for r in runs), Decimal('0'))
    context = {
        'month_year': month_year,
        'branches': branches,
        'run_count': len(runs),
        'total_net': total_net,
    }
    return render(request, 'attendance/payroll_summary.html', context)


@staff_member_required
def payslip_pdf(request, run_id):
    """
    A printable/downloadable payslip for one PayrollRun, in the
    terse layout confirmed cell-for-cell from June_2026.xlsx's
    Salary Slip tabs.
    """
    run = get_object_or_404(PayrollRun.objects.select_related('employee', 'employee__branch'), pk=run_id)
    year, month = run.month_year.split('-')
    month_label = f"{calendar.month_name[int(month)]} {year}"

    # "Serial #" on the sample sheet is each employee's row position within
    # their Unit + employment-type group's printed list for that month
    # (e.g. 'Salary Sheet'!A7) -- not a stored ID. Reconstruct it the same
    # way: position within that group, ordered by name, for this month_year.
    group_ids = list(
        PayrollRun.objects.filter(
            month_year=run.month_year,
            employee__branch=run.employee.branch,
            employee__employment_type=run.employee.employment_type,
        )
        .order_by('employee__name')
        .values_list('employee_id', flat=True)
    )
    serial_number = group_ids.index(run.employee_id) + 1 if run.employee_id in group_ids else run.employee_id

    context = {
        'run': run,
        'month_label': month_label,
        'generated_date': date_cls.today(),
        'serial_number': serial_number,
    }
    html = render_to_string('attendance/payslip.html', context)

    pdf_buffer = io.BytesIO()
    result = pisa.CreatePDF(src=html, dest=pdf_buffer)
    if result.err:
        return HttpResponse('Could not generate payslip PDF.', status=500)

    safe_name = run.employee.name.replace(' ', '_')
    filename = f"payslip_{safe_name}_{run.month_year}.pdf"
    response = HttpResponse(pdf_buffer.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


@staff_member_required
def run_payroll_view(request):
    """
    The in-app payroll runner -- shares run_payroll_for_month()
    with a management command so the payroll math only lives in
    one place.
    """
    prefill_month = request.GET.get('month') or date_cls.today().strftime('%Y-%m')

    if request.method == 'POST':
        month_input = request.POST.get('month_year', '').strip()
        include_inactive = bool(request.POST.get('include_inactive'))
        try:
            result = run_payroll_for_month(month_input, include_inactive=include_inactive)
        except InvalidMonthYear as exc:
            messages.error(request, str(exc))
            return redirect(f"{reverse('run_payroll')}?month={month_input}")

        if result['total_employees'] == 0:
            messages.warning(request, 'No employees to run payroll for.')
        else:
            summary = (
                f"Payroll run complete for {result['month_year']} — "
                f"{result['processed']} employee(s) processed."
            )
            if result['skipped_not_yet_joined']:
                summary += f" {result['skipped_not_yet_joined']} skipped (joined after this month)."
            if result['skipped_locked']:
                summary += f" {result['skipped_locked']} skipped (locked -- already finalized)."
            messages.success(request, summary)
        return redirect(f"{reverse('payroll_summary')}?month={result['month_year']}")

    context = {'prefill_month': prefill_month}
    return render(request, 'attendance/run_payroll.html', context)


@staff_member_required
def run_weekly_payroll_view(request):
    """
    The in-app runner for Weekly-paid employees -- a separate cadence
    from the monthly run above. Always normalizes whatever date is
    picked to that week's Monday, so it doesn't matter which day of
    the week someone happens to click.
    """
    prefill_date = request.GET.get('week_start') or date_cls.today().isoformat()

    if request.method == 'POST':
        picked = _parse_date(request.POST.get('week_start'))
        include_inactive = bool(request.POST.get('include_inactive'))
        if picked is None:
            messages.error(request, 'Enter a valid date.')
            return redirect(reverse('run_weekly_payroll'))

        week_start = picked - timedelta(days=picked.weekday())
        result = run_weekly_payroll_for_week(week_start, include_inactive=include_inactive)

        if result['total_employees'] == 0:
            messages.warning(request, 'No Weekly-paid employees to run payroll for.')
        else:
            summary = (
                f"Weekly payroll run complete for {result['week_start']} – {result['week_end']} — "
                f"{result['processed']} employee(s) processed."
            )
            if result['skipped_not_yet_joined']:
                summary += f" {result['skipped_not_yet_joined']} skipped (joined after this week)."
            if result['skipped_locked']:
                summary += f" {result['skipped_locked']} skipped (locked -- already finalized)."
            messages.success(request, summary)
        return redirect(reverse('admin:attendance_weeklypayrollrun_changelist'))

    context = {'prefill_date': prefill_date, 'label': 'Weekly', 'run_url': reverse('run_weekly_payroll')}
    return render(request, 'attendance/run_weekly_or_daily_payroll.html', context)


@staff_member_required
def run_daily_payroll_view(request):
    """The in-app runner for Daily-paid employees -- a separate cadence from the monthly run above."""
    prefill_date = request.GET.get('work_date') or date_cls.today().isoformat()

    if request.method == 'POST':
        work_date = _parse_date(request.POST.get('work_date'))
        include_inactive = bool(request.POST.get('include_inactive'))
        if work_date is None:
            messages.error(request, 'Enter a valid date.')
            return redirect(reverse('run_daily_payroll'))

        result = run_daily_payroll_for_day(work_date, include_inactive=include_inactive)

        if result['total_employees'] == 0:
            messages.warning(request, 'No Daily-paid employees to run payroll for.')
        else:
            summary = (
                f"Daily payroll run complete for {result['work_date']} — "
                f"{result['processed']} employee(s) processed."
            )
            if result['skipped_not_yet_joined']:
                summary += f" {result['skipped_not_yet_joined']} skipped (joined after this day)."
            if result['skipped_locked']:
                summary += f" {result['skipped_locked']} skipped (locked -- already finalized)."
            messages.success(request, summary)
        return redirect(reverse('admin:attendance_dailypayrollrun_changelist'))

    context = {'prefill_date': prefill_date, 'label': 'Daily', 'run_url': reverse('run_daily_payroll')}
    return render(request, 'attendance/run_weekly_or_daily_payroll.html', context)


class FirstRunSetupForm(forms.Form):
    username = forms.CharField(max_length=150)
    password = forms.CharField(widget=forms.PasswordInput, min_length=8)
    password_confirm = forms.CharField(widget=forms.PasswordInput, label='Confirm password')

    def clean(self):
        cleaned = super().clean()
        p1, p2 = cleaned.get('password'), cleaned.get('password_confirm')
        if p1 and p2 and p1 != p2:
            self.add_error('password_confirm', "Passwords don't match.")
        username = cleaned.get('username')
        if username and User.objects.filter(username=username).exists():
            self.add_error('username', 'That username is already taken.')
        return cleaned


def home_redirect(request):
    """
    Step 9.2: where the desktop app's window lands first (it opens
    pointed at '/'). Sends a first-ever launch to the one-time setup
    page (there's no terminal to run `createsuperuser` from in the
    packaged app); everyone else goes straight to the admin.
    """
    if not User.objects.filter(is_superuser=True).exists():
        return redirect('first_run_setup')
    return redirect('/admin/')


def first_run_setup(request):
    """
    Step 9.2: a one-time "create your admin login" page, standing in for
    `manage.py createsuperuser` since the packaged desktop app has no
    terminal to run it from. Redirects away once an admin account
    already exists, so this can't be used to create a second one later
    by just revisiting the URL.
    """
    if User.objects.filter(is_superuser=True).exists():
        return redirect('/admin/')

    if request.method == 'POST':
        form = FirstRunSetupForm(request.POST)
        if form.is_valid():
            user = User.objects.create_superuser(
                username=form.cleaned_data['username'],
                email='',
                password=form.cleaned_data['password'],
            )
            user.backend = 'django.contrib.auth.backends.ModelBackend'
            auth_login(request, user)
            messages.success(request, 'Admin account created — you are now logged in.')
            return redirect('/admin/')
    else:
        form = FirstRunSetupForm()

    return render(request, 'attendance/first_run_setup.html', {'form': form})
