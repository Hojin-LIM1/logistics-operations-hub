from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("orders", "0001_initial")]

    operations = [
        migrations.AddConstraint(
            model_name="orderitem",
            constraint=models.CheckConstraint(
                condition=models.Q(cancelled_quantity__lte=models.F("ordered_quantity")),
                name="orders_cancelled_not_over_ordered",
            ),
        ),
        migrations.AddConstraint(
            model_name="orderitem",
            constraint=models.CheckConstraint(
                condition=models.Q(unit_price__gte=0),
                name="orders_unit_price_non_negative",
            ),
        ),
        migrations.AddConstraint(
            model_name="orderitem",
            constraint=models.CheckConstraint(
                condition=models.Q(paid_amount__gte=0),
                name="orders_item_paid_amount_non_negative",
            ),
        ),
        migrations.AddConstraint(
            model_name="payment",
            constraint=models.CheckConstraint(
                condition=models.Q(paid_amount__gte=0),
                name="orders_payment_paid_non_negative",
            ),
        ),
        migrations.AddConstraint(
            model_name="payment",
            constraint=models.CheckConstraint(
                condition=models.Q(refunded_amount__gte=0),
                name="orders_payment_refunded_non_negative",
            ),
        ),
    ]
