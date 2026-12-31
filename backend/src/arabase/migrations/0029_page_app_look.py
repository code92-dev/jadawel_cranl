from django.db import migrations, models


def keep_the_look_of_made_pages(apps, schema_editor):
    """Every page made before this one was drawn in sage, and stays so."""

    apps.get_model("arabase", "PageApp").objects.filter(
        requested_manifest__kit=True
    ).update(look="sage")


class Migration(migrations.Migration):
    dependencies = [
        ("arabase", "0028_labib_account"),
    ]

    operations = [
        migrations.AddField(
            model_name="pageapp",
            name="look",
            field=models.CharField(
                choices=[("mono", "Black and white"), ("sage", "Sage")],
                db_default="mono",
                default="mono",
                help_text="The kit's colours this page is drawn in.",
                max_length=16,
            ),
        ),
        migrations.RunPython(keep_the_look_of_made_pages, migrations.RunPython.noop),
    ]
