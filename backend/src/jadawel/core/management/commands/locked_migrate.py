import contextlib
import time

from django.conf import settings
from django.core.management.commands.migrate import Command as MigrateCommand
from django.db import DatabaseError, OperationalError, connections, transaction

from loguru import logger

LOCKED_MIGRATE_CMD_CONNECTION_ALIAS = "locked_migrate_cmd_connection"

# How long a migration waits for a lock. Everything else that needs the table waits
# along, so it must be short.
LOCK_TIMEOUT = "3s"
LOCK_RETRY_PAUSE_SECONDS = 5
LOCK_RETRY_TOTAL_SECONDS = 600
# lock_not_available and deadlock_detected.
LOCK_CONFLICT_PGCODES = ("55P03", "40P01")


class Command(MigrateCommand):
    help = (
        "Runs the migrate command wrapped in a postgres advisory lock to prevent "
        "multiple containers "
        "or processes running migrations at the same time. "
        "You should pretty much always use this command rather than the default "
        "migrate but it is critical to always use this command in any deployment of "
        "Jadawel which has multiple Jadawel containers or backend services running to "
        "prevent concurrency related migrations bugs."
    )

    def add_arguments(self, parser):
        super().add_arguments(parser)
        parser.add_argument(
            "--lock-id",
            type=int,
            default=settings.MIGRATION_LOCK_ID,
            help="Lock ID for the PostgreSQL advisory lock used to wrap the migrate "
            "command.",
        )

    def handle(self, *args, **options):
        lock_id = options.pop("lock_id")

        # We need to use a brand new, separate database connection as we need an
        # open transaction to hold the pg_advisory_xact_lock. However, we can't then
        # use this same connection to run the migrations as many of them run
        # non-atomically outside a transaction.
        separate_lock_connection = connections.create_connection("default")
        connections[LOCKED_MIGRATE_CMD_CONNECTION_ALIAS] = separate_lock_connection
        try:
            with transaction.atomic(using=LOCKED_MIGRATE_CMD_CONNECTION_ALIAS):
                self.acquire_lock(separate_lock_connection, lock_id)
                self.migrate_with_lock_timeout(*args, **options)
            logger.info(
                f"Migration complete, the migration lock has now been released."
            )
        finally:
            # Be sure the connection gets closed as we made it ourselves and there's
            # no harm calling close multiple times
            separate_lock_connection.close()

    def migrate_with_lock_timeout(self, *args, **options):
        """
        Migrates while the previous version of Jadawel is still running. Changing a
        table waits for every open transaction that uses it, which can take minutes, and
        everything that needs the table afterwards waits behind the migration. So a
        migration only waits a few seconds, and then all of it is tried again later.

        Repeating is safe: a migration that is atomic leaves nothing behind when it
        fails, and the ones that were done before it aren't repeated.
        """

        self.migrated_connection = connections[options["database"]]
        with self.migrated_connection.cursor() as cursor:
            cursor.execute("SHOW lock_timeout")
            self.original_lock_timeout = cursor.fetchone()[0]

        self.current_migration = None
        started_at = time.monotonic()
        while True:
            try:
                return super().handle(*args, **options)
            except OperationalError as e:
                with contextlib.suppress(DatabaseError):
                    self.set_lock_timeout(self.original_lock_timeout)

                elapsed = time.monotonic() - started_at
                if (
                    getattr(e.__cause__, "pgcode", None) not in LOCK_CONFLICT_PGCODES
                    or elapsed + LOCK_RETRY_PAUSE_SECONDS > LOCK_RETRY_TOTAL_SECONDS
                ):
                    raise

                logger.warning(
                    f"The migration {self.current_migration} has to wait for a "
                    "transaction that uses the same table. Trying again in "
                    f"{LOCK_RETRY_PAUSE_SECONDS} seconds, for at most "
                    f"{LOCK_RETRY_TOTAL_SECONDS} seconds in total "
                    f"({int(elapsed)} so far). {str(e).strip()}"
                )
                time.sleep(LOCK_RETRY_PAUSE_SECONDS)

    def migration_progress_callback(self, action, migration=None, fake=False):
        super().migration_progress_callback(action, migration, fake)

        if action in ("apply_start", "unapply_start"):
            self.current_migration = migration
            # One that isn't atomic keeps what it did before it failed, so it's never
            # interrupted. These mostly make indexes concurrently, which has to wait for
            # open transactions but doesn't make anything else wait.
            if migration.atomic:
                self.set_lock_timeout(LOCK_TIMEOUT)
        elif action in ("apply_success", "unapply_success"):
            self.set_lock_timeout(self.original_lock_timeout)

    def set_lock_timeout(self, value):
        with self.migrated_connection.cursor() as cursor:
            cursor.execute("SELECT set_config('lock_timeout', %s, false)", [value])

    def acquire_lock(self, lock_connection, lock_id):
        with lock_connection.cursor() as cursor:
            logger.info(
                f"Attempting to lock the postgres advisory lock with id: {lock_id} "
                "You can disable using locked_migrate by default and switch back to the "
                "non-locking version by setting JADAWEL_DISABLE_LOCKED_MIGRATIONS=true"
            )
            # We are forced to use a xact lock to ensure this works properly with
            # pgbouncer, see
            # https://prog.world/synchronizing-applications-using
            # -advisory-locks-postgresql-what-is-it-why-and-the-nuances-of-working-
            # with-pgbouncer/
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [lock_id])
            logger.info(f"Acquired the lock, proceeding with migration.")
