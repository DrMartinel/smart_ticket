import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("itsm_mock", "0004_no_second_approval"),
        ("review", "0001_initial"),
    ]

    operations = [
        migrations.AlterField(
            model_name="runbookexecution",
            name="review_item",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="runbook_executions",
                to="review.reviewitem",
            ),
        ),
    ]
