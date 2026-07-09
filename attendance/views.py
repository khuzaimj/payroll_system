import csv
import io
from datetime import date as date_cls
from datetime import datetime
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth import get_user_model
from django.contrib.auth import login as auth_login
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from xhtml2pdf import pisa

from .forms import DailyAttendanceEntryFormSet
from .models import Attendance, Employee, PayrollRun
from .payroll import InvalidMonthYear, run_payroll_for_month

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
def payroll_summary(request):
    """
    Step 5.1: every employee's payroll for one chosen month, at a glance,
    with links through to a printable payslip (Step 5.2) or a CSV export
    of the whole month (Step 5.3).
    """
    month_year = _valid_month_year(request.GET.get('month')) or date_cls.today().strftime('%Y-%m')
    runs = list(
        PayrollRun.objects.filter(month_year=month_year)
        .select_related('employee')
        .order_by('employee__name')
    )
    total_net = sum((r.net_salary for r in runs), Decimal('0'))
    context = {
        'month_year': month_year,
        'runs': runs,
        'run_count': len(runs),
        'total_net': total_net,
    }
    return render(request, 'attendance/payroll_summary.html', context)


@staff_member_required
def payslip_pdf(request, run_id):
    """Step 5.2: a printable/downloadable payslip for one PayrollRun."""
    run = get_object_or_404(PayrollRun.objects.select_related('employee'), pk=run_id)
    html = render_to_string('attendance/payslip.html', {'run': run})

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
def payroll_csv_export(request, month_year):
    """Step 5.3: the whole month's payroll table as a CSV download."""
    month_year = _valid_month_year(month_year) or month_year
    runs = (
        PayrollRun.objects.filter(month_year=month_year)
        .select_related('employee')
        .order_by('employee__name')
    )

    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = f'attachment; filename="payroll_{month_year}.csv"'

    writer = csv.writer(response)
    writer.writerow([
        'Employee', 'Month', 'Scheduled Hours', 'Worked Hours',
        'Attendance %', 'Gross Salary', 'Advances', 'Net Salary',
    ])
    for r in runs:
        writer.writerow([
            r.employee.name, r.month_year, r.total_scheduled_hours, r.total_worked_hours,
            r.attendance_pct, r.gross_salary, r.total_advances, r.net_salary,
        ])
    return response


@staff_member_required
def run_payroll_view(request):
    """
    Step 9.1: the in-app equivalent of `manage.py run_payroll` -- a
    packaged desktop app has no terminal, so this needs to be reachable
    as a page/button instead. Shares run_payroll_for_month() with the
    management command so the payroll math only lives in one place.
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
            messages.success(request, summary)
        return redirect(f"{reverse('payroll_summary')}?month={result['month_year']}")

    context = {'prefill_month': prefill_month}
    return render(request, 'attendance/run_payroll.html', context)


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
