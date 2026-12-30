from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models


class Migration(migrations.Migration):
    # The index is made without locking the table, which can't be done in a transaction.
    atomic = False

    dependencies = [
        ("automation", "0034_wait_node"),
    ]

    operations = [
        # A first try that was interrupted leaves an index that isn't valid.
        migrations.RunSQL(
            "DROP INDEX CONCURRENTLY IF EXISTS wa_node_hist_waiting_idx",
            migrations.RunSQL.noop,
        ),
        AddIndexConcurrently(
            model_name="automationnodehistory",
            index=models.Index(
                condition=models.Q(("resume_state__isnull", False)),
                fields=["resume_at"],
                name="wa_node_hist_waiting_idx",
            ),
        ),
    ]
