from django.db import migrations

# A server version from before the MCP sign-in doesn't know these tables, so it can't
# delete the rows of a user it deletes, and the foreign keys would then refuse the
# deletion. With the cascade in the database, going back to such a version is safe.
# Only the constraints change, no columns, so Django sees no difference.
TABLES = (
    "oauth2_provider_accesstoken",
    "oauth2_provider_application",
    "oauth2_provider_devicegrant",
    "oauth2_provider_grant",
    "oauth2_provider_idtoken",
    "oauth2_provider_refreshtoken",
)


def _recreate_user_foreign_keys(schema_editor, on_delete: str) -> None:
    quote = schema_editor.quote_name
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT source.relname, constraints.conname, attribute.attname
            FROM pg_constraint constraints
            JOIN pg_class source ON source.oid = constraints.conrelid
            JOIN pg_attribute attribute
              ON attribute.attrelid = constraints.conrelid
             AND attribute.attnum = constraints.conkey[1]
            WHERE constraints.contype = 'f'
              AND constraints.confrelid = 'auth_user'::regclass
              AND source.relname = ANY(%s)
              AND pg_table_is_visible(source.oid)
            """,
            [list(TABLES)],
        )
        for table, constraint, column in cursor.fetchall():
            cursor.execute(
                f"ALTER TABLE {quote(table)} "
                f"DROP CONSTRAINT {quote(constraint)}, "
                f"ADD CONSTRAINT {quote(constraint)} FOREIGN KEY ({quote(column)}) "
                f"REFERENCES {quote('auth_user')} ({quote('id')}) {on_delete} "
                "DEFERRABLE INITIALLY DEFERRED"
            )


def forward(apps, schema_editor):
    _recreate_user_foreign_keys(schema_editor, "ON DELETE CASCADE")


def reverse(apps, schema_editor):
    _recreate_user_foreign_keys(schema_editor, "")


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0121_mcp_endpoint_oauth_grants"),
        ("oauth2_provider", "0022_refreshtoken_token_family_index"),
    ]

    operations = [migrations.RunPython(forward, reverse)]
