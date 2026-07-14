from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('attendance', '0006_branch_remove_employee_unit_alter_advance_id_and_more'),
    ]

    operations = [
        migrations.DeleteModel(
            name='PayrollRun',
        ),
    ]
