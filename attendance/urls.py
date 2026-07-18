from django.urls import path

from . import views

urlpatterns = [
    path('daily-entry/', views.daily_entry, name='daily_entry'),
    path('payroll/summary/', views.payroll_summary, name='payroll_summary'),
    path('payroll/run/', views.run_payroll_view, name='run_payroll'),
    path('payroll/payslip/<int:run_id>/', views.payslip_pdf, name='payslip_pdf'),
    path('payroll/weekly/run/', views.run_weekly_payroll_view, name='run_weekly_payroll'),
    path('payroll/daily/run/', views.run_daily_payroll_view, name='run_daily_payroll'),
    path('overtime/summary/', views.overtime_summary, name='overtime_summary'),
    path('overtime/slip/<int:entry_id>/', views.overtime_slip_pdf, name='overtime_slip_pdf'),
]
