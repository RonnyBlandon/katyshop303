from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('product', '0002_alter_product_name')]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.AlterField(
                    model_name='product',
                    name='description',
                    field=models.TextField(),
                ),
            ],
            database_operations=[],
        ),
    ]
