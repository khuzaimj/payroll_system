from django.urls import path

from . import views

urlpatterns = [
    path('daily-entry/', views.daily_entry, name='daily_entry'),
    path('payroll/summary/', views.payroll_summary, name='payroll_summary'),
    path('payroll/run/', views.run_payroll_view, name='run_payroll'),
    path('payroll/payslip/<int:run_id>/', views.payslip_pdf, name='payslip_pdf'),
    path('payroll/export/<str:month_year>/', views.payroll_csv_export, name='payroll_csv_export'),
]
