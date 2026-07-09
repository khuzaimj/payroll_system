from datetime import date, time
from attendance.models import Employee, Advance, Attendance

Employee.objects.filter(active=True, name__startswith='[TEST]').update(active=False)

employees = [
    Employee(name='Ahmed Khan', shift_start=time(9,0), shift_end=time(17,0), monthly_salary=50000, join_date=date(2024,1,1)),
    Employee(name='Fatima Ali', shift_start=time(9,0), shift_end=time(17,0), monthly_salary=45000, join_date=date(2024,3,15)),
    Employee(name='Omar Hassan', shift_start=time(10,0), shift_end=time(18,0), monthly_salary=42000, join_date=date(2024,6,1)),
    Employee(name='Zara Malik', shift_start=time(8,0), shift_end=time(16,0), monthly_salary=55000, join_date=date(2023,11,1)),
    Employee(name='Bilal Sheikh', shift_start=time(22,0), shift_end=time(6,0), monthly_salary=60000, join_date=date(2025,1,1)),
    Employee(name='Aisha Raza', shift_start=time(9,0), shift_end=time(17,0), monthly_salary=38000, join_date=date(2025,8,15)),
    Employee(name='Tariq Mehmood', shift_start=time(7,0), shift_end=time(15,0), monthly_salary=48000, join_date=date(2024,9,1)),
    Employee(name='Sana Javed', shift_start=time(9,0), shift_end=time(17,0), monthly_salary=40000, join_date=date(2026,8,10)),
]
for emp in employees:
    emp.save()

Advance.objects.create(employee=employees[0], date_given=date(2026,8,5), amount=3000, note='Salary advance')

active_count = Employee.objects.exclude(name__startswith='[TEST]').filter(active=True).count()
print(f'Created {active_count} active employees for shadow month')
print('Advance: Ahmed Khan - 3000 on 2026-08-05')
print('Ready for August 2026 shadow run')
