from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("security", "0003_no_threshold_approval"),
    ]

    operations = [
        migrations.AlterField(
            model_name="securityalert",
            name="kind",
            field=models.CharField(
                choices=[
                    ("pii_critical", "pii_critical"),
                    ("credential_in_reply", "credential_in_reply"),
                    ("refresh_token_reused", "refresh_token_reused"),
                    ("break_glass_sign_in", "break_glass_sign_in"),
                    ("break_glass_in_keycloak", "break_glass_in_keycloak"),
                    ("injection_detected", "injection_detected"),
                    ("pii_mask_failed", "pii_mask_failed"),
                    ("agent_injection_detected", "agent_injection_detected"),
                    ("agent_injection_in_result", "agent_injection_in_result"),
                    ("agent_mask_failed", "agent_mask_failed"),
                    ("agent_pii_critical", "agent_pii_critical"),
                    ("ambiguous_role", "ambiguous_role"),
                    ("reveal_rate_limited", "reveal_rate_limited"),
                    ("decrypt_failed", "decrypt_failed"),
                    ("reveal_failed", "reveal_failed"),
                    ("access_denied_burst", "access_denied_burst"),
                ],
                max_length=40,
            ),
        ),
    ]
