from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models


class Migration(migrations.Migration):
    # The index is made without locking the table, which can't be done in a transaction.
    atomic = False

    dependencies = [
        ("automation", "0034_wait_node"),
    ]

    operations = [
        AddIndexConcurrently(
            model_name="automationnodehistory",
            index=models.Index(
                condition=models.Q(("status", "waiting")),
                fields=["resume_at"],
                name="wa_node_hist_waiting_idx",
            ),
        ),
    ]
