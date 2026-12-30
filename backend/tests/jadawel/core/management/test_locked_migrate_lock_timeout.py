import threading
from types import SimpleNamespace
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.commands.migrate import Command as MigrateCommand
from django.db import OperationalError, connection, connections, transaction

import pytest

COMMAND = "jadawel.core.management.commands.locked_migrate"
TABLE = "core_settings"


def fake_migration(atomic=True):
    """
    Replaces what Django does for the migrate command with one migration that needs to
    lock a table, and counts how often it's tried.
    """

    tries = []

    def handle(self, *args, **options):
        self.verbosity = 0
        migration = SimpleNamespace(atomic=atomic)
        self.migration_progress_callback("apply_start", migration)
        with connection.cursor() as cursor:
            cursor.execute("SHOW lock_timeout")
            tries.append(cursor.fetchone()[0])
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(f"LOCK TABLE {TABLE} IN ACCESS EXCLUSIVE MODE")
        self.migration_progress_callback("apply_success", migration)

    return tries, handle


@pytest.fixture
def table_in_use():
    """Another connection that keeps a transaction open which uses the table."""

    ready, release = threading.Event(), threading.Event()

    def use_table():
        other = connections.create_connection("default")
        try:
            other.set_autocommit(False)
            with other.cursor() as cursor:
                cursor.execute(f"SELECT 1 FROM {TABLE}")
                ready.set()
                release.wait(30)
            other.rollback()
        finally:
            other.close()

    thread = threading.Thread(target=use_table)
    thread.start()
    assert ready.wait(10)
    yield release
    release.set()
    thread.join()


def current_lock_timeout():
    with connection.cursor() as cursor:
        cursor.execute("SHOW lock_timeout")
        return cursor.fetchone()[0]


@pytest.mark.django_db(transaction=True)
@patch(f"{COMMAND}.LOCK_TIMEOUT", "100ms")
def test_a_migration_that_has_to_wait_is_tried_again(table_in_use):
    tries, handle = fake_migration()

    def pause(seconds):
        # The table can be used by others between the tries.
        with connection.cursor() as cursor:
            cursor.execute(f"SELECT 1 FROM {TABLE}")
        assert current_lock_timeout() == "0"
        if len(tries) == 2:
            table_in_use.set()

    with (
        patch.object(MigrateCommand, "handle", handle),
        patch(f"{COMMAND}.time.sleep", side_effect=pause),
    ):
        call_command("locked_migrate")

    assert len(tries) >= 3
    assert set(tries) == {"100ms"}
    assert current_lock_timeout() == "0"


@pytest.mark.django_db(transaction=True)
@patch(f"{COMMAND}.LOCK_TIMEOUT", "100ms")
@patch(f"{COMMAND}.LOCK_RETRY_PAUSE_SECONDS", 0.1)
@patch(f"{COMMAND}.LOCK_RETRY_TOTAL_SECONDS", 1)
def test_it_gives_up_after_a_while(table_in_use):
    tries, handle = fake_migration()

    with (
        patch.object(MigrateCommand, "handle", handle),
        pytest.raises(OperationalError, match="lock timeout"),
    ):
        call_command("locked_migrate")

    assert 1 < len(tries) <= 10
    assert current_lock_timeout() == "0"


@pytest.mark.django_db(transaction=True)
def test_a_migration_that_isnt_atomic_is_never_interrupted():
    tries, handle = fake_migration(atomic=False)

    with patch.object(MigrateCommand, "handle", handle):
        call_command("locked_migrate")

    assert tries == ["0"]


@pytest.mark.django_db(transaction=True)
def test_other_errors_fail_at_once():
    with (
        patch.object(
            MigrateCommand, "handle", side_effect=OperationalError("disk full")
        ) as mock_handle,
        pytest.raises(OperationalError, match="disk full"),
    ):
        call_command("locked_migrate")

    assert mock_handle.call_count == 1
