from django.db import migrations


def set_null_in_database(table, column, target_table):
    """
    Adds a foreign key that the database itself sets to null when its target is deleted.

    Django sets it to null only for the models it knows. An older image doesn't know a
    model that was added later, so it couldn't delete the target of such a model anymore.
    """

    return migrations.RunSQL(
        f'ALTER TABLE "{table}" ADD CONSTRAINT "{table}_{column}_set_null" '
        f'FOREIGN KEY ("{column}") REFERENCES "{target_table}" ("id") '
        "ON DELETE SET NULL DEFERRABLE INITIALLY DEFERRED",
        reverse_sql=f'ALTER TABLE "{table}" DROP CONSTRAINT "{table}_{column}_set_null"',
    )
