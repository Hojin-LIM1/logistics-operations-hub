from decimal import Decimal

import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0001_initial"),
        ("orders", "0002_v020_financial_constraints"),
        ("returns", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="returnrequest",
            name="approved_refund_amount",
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                max_digits=14,
                null=True,
                validators=[django.core.validators.MinValueValidator(Decimal("0"))],
            ),
        ),
        migrations.AddConstraint(
            model_name="returnrequest",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(approved_refund_amount__isnull=True)
                    | (
                        models.Q(approved_refund_amount__gte=0)
                        & models.Q(approved_refund_amount__lte=models.F("expected_refund_amount"))
                    )
                ),
                name="returns_approved_refund_within_expected",
            ),
        ),
        migrations.AddConstraint(
            model_name="returnrequest",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(final_refund_amount__isnull=True)
                    | (
                        models.Q(approved_refund_amount__isnull=False)
                        & models.Q(final_refund_amount__gte=0)
                        & models.Q(final_refund_amount__lte=models.F("approved_refund_amount"))
                    )
                ),
                name="returns_final_refund_within_approved",
            ),
        ),
    ]
