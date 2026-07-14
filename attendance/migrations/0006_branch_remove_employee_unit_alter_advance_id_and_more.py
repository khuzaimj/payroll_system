from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('attendance', '0005_regularpayrollrun'),
    ]

    operations = [
        migrations.RenameModel('Unit', 'Branch'),
        migrations.RenameField('Employee', 'unit', 'branch'),
        migrations.AlterModelOptions(
            name='branch',
            options={'ordering': ['name'], 'verbose_name': 'Branch', 'verbose_name_plural': 'Branches'},
        ),
    ]
