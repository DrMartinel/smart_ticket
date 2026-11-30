"""Drops the held decision and the clarifying questions (ADR-0060)."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("tickets", "0022_hand_held_tickets_to_people")]

    operations = [
        migrations.RemoveField(model_name="ticket", name="held_decision"),
        migrations.DeleteModel(name="TicketClarification"),
    ]
