from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("orders", "0002_v020_financial_constraints"),
        ("refunds", "0001_initial"),
        ("returns", "0002_v020_approved_refund"),
    ]

    operations = [
        migrations.AddConstraint(
            model_name="refund",
            constraint=models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name="refunds_amount_positive",
            ),
        ),
    ]
