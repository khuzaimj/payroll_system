import os
import django
from datetime import time, date

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'payroll_system.settings')
django.setup()

from attendance.models import Employee

test_employees = [
    {"name": "Alice Smith", "shift_start": time(9, 0), "shift_end": time(17, 0), "monthly_salary": 5000.00, "join_date": date(2025, 1, 15)},
    {"name": "Bob Jones", "shift_start": time(8, 0), "shift_end": time(16, 0), "monthly_salary": 4500.00, "join_date": date(2025, 3, 10)},
    {"name": "Charlie Brown", "shift_start": time(22, 0), "shift_end": time(6, 0), "monthly_salary": 6000.00, "join_date": date(2024, 11, 1)},
    {"name": "Diana Prince", "shift_start": time(10, 0), "shift_end": time(18, 0), "monthly_salary": 5500.00, "join_date": date(2026, 2, 20)},
    {"name": "Eve Adams", "shift_start": time(9, 0), "shift_end": time(17, 0), "monthly_salary": 4000.00, "join_date": date(2026, 5, 5)},
]

for emp_data in test_employees:
    emp, created = Employee.objects.get_or_create(name=emp_data["name"], defaults=emp_data)
    if created:
        print(f"Created employee: {emp.name}")
    else:
        print(f"Employee already exists: {emp.name}")
