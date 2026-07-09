import os
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'payroll_system.settings')
django.setup()

from attendance.models import Employee

updates = {
    "Alice Smith": 150000.00,
    "Bob Jones": 120000.00,
    "Charlie Brown": 200000.00,
    "Diana Prince": 180000.00,
    "Eve Adams": 95000.00,
}

for name, salary in updates.items():
    Employee.objects.filter(name=name).update(monthly_salary=salary)
    print(f"Updated {name}'s salary to {salary} PKR")
