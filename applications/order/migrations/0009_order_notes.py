from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('order', '0008_paymentattempt_paypal_invoice_id_paymentevent_amount_and_more')]
    operations = [
        migrations.AddField(model_name='order', name='notes',
                            field=models.TextField(blank=True, default='', max_length=1000)),
    ]
