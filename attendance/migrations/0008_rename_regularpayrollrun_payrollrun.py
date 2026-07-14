from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('attendance', '0007_delete_payrollrun'),
    ]

    operations = [
        migrations.RenameModel('RegularPayrollRun', 'PayrollRun'),
    ]
