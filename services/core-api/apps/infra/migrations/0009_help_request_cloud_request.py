from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("infra", "0008_help_problems_access_quota_security")]

    operations = [
        migrations.RemoveConstraint(model_name="helprequest", name="uq_help_request"),
        migrations.RenameField("helprequest", "request_id", "filing_id"),
        migrations.RenameField("helprequest", "failed_request_id", "cloud_request_id"),
        migrations.RenameField("helprequest", "failed_status", "request_status"),
        migrations.RenameField("helprequest", "failed_action", "request_action"),
        migrations.RenameField("helprequest", "failed_at", "request_at"),
        migrations.AddConstraint(
            model_name="helprequest",
            constraint=models.UniqueConstraint(
                fields=["person", "filing_id"], name="uq_help_request"
            ),
        ),
    ]
