import smtplib
import threading
from collections import Counter
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from django.core import mail
from django.core.cache import cache
from django.core.mail import EmailMessage, EmailMultiAlternatives, get_connection
from django.core.mail.backends.locmem import EmailBackend as LocmemBackend
from django.db import OperationalError, connection, transaction
from django.db.models import Q

import pytest
from celery.exceptions import Retry
from freezegun import freeze_time

from arabase.outgoing_email import queue
from arabase.outgoing_email.models import OutgoingEmail
from arabase.tasks import queue_emails_of_previous_version, send_waiting_emails
from jadawel.config.celery import app
from jadawel.core.emails import (
    EMAIL_PRIORITY_BULK,
    EMAIL_PRIORITY_NORMAL,
    EMAIL_PRIORITY_URGENT,
    EmailPendingVerificationEmail,
    NotificationsSummaryEmail,
    WorkspaceInvitationEmail,
)
from jadawel.core.models import UserProfile
from jadawel.core.notifications.handler import NotificationHandler
from jadawel.core.notifications.models import NotificationRecipient
from jadawel.core.user.emails import ChangeEmailConfirmationEmail, ResetPasswordEmail

NOW = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)
Status = OutgoingEmail.Status


class FakeMailServer(LocmemBackend):
    """Delivers to `mail.outbox`, unless it is told to fail."""

    open_error = None
    # Subject to exception.
    refused = {}
    opened = 0

    def open(self):
        type(self).opened += 1
        if self.open_error:
            raise self.open_error

    def send_messages(self, messages):
        for message in messages:
            if message.subject in self.refused:
                raise self.refused[message.subject]
        return super().send_messages(messages)


@pytest.fixture(autouse=True)
def mail_server(settings):
    settings.EMAIL_BACKEND = "arabase.outgoing_email.backend.QueuedEmailBackend"
    settings.CELERY_EMAIL_BACKEND = f"{__name__}.FakeMailServer"
    settings.MAX_EMAILS_PER_MINUTE = 0
    FakeMailServer.open_error = None
    FakeMailServer.refused = {}
    FakeMailServer.opened = 0
    cache.clear()
    with patch.object(send_waiting_emails, "apply_async") as wake_up:
        FakeMailServer.wake_up = wake_up
        yield FakeMailServer
    cache.clear()


def queue_email(subject, priority=EMAIL_PRIORITY_NORMAL, **kwargs):
    message = EmailMessage(subject, "Body", "from@test.nl", ["to@test.nl"], **kwargs)
    message.email_priority = priority
    assert message.send() == 1
    return OutgoingEmail.objects.latest("id")


def delivered():
    return [message.subject for message in mail.outbox]


@pytest.mark.django_db
def test_message_arrives_as_it_was_sent():
    message = EmailMultiAlternatives(
        "إعادة تعيين",
        "Plain",
        "from@test.nl",
        ["to@test.nl"],
        cc=["cc@test.nl"],
        bcc=["bcc@test.nl"],
        reply_to=["reply@test.nl"],
        headers={"X-Test": "1"},
    )
    message.attach_alternative("<b>HTML</b>", "text/html")
    message.attach("a.bin", b"\x00\xff", "application/octet-stream")
    message.attach("a.txt", "نص", "text/plain")
    message.send()

    assert mail.outbox == []
    assert queue.send_waiting() is None

    [received] = mail.outbox
    assert received.subject == "إعادة تعيين"
    assert received.recipients() == ["to@test.nl", "cc@test.nl", "bcc@test.nl"]
    assert received.reply_to == ["reply@test.nl"]
    assert received.extra_headers["X-Test"] == "1"
    assert [tuple(a) for a in received.alternatives] == [("<b>HTML</b>", "text/html")]
    assert [tuple(a) for a in received.attachments] == [
        ("a.bin", b"\x00\xff", "application/octet-stream"),
        ("a.txt", "نص", "text/plain"),
    ]


@pytest.mark.django_db
def test_waiting_message_is_not_readable_and_is_emptied_once_sent():
    email = queue_email("Secret link")
    assert email.sealed_message
    assert "Secret" not in email.sealed_message

    queue.send_waiting()

    email.refresh_from_db()
    assert email.status == Status.SENT
    assert email.sealed_message == ""


@pytest.mark.django_db
def test_message_without_recipients_is_not_queued():
    message = EmailMessage("Nobody", "Body", "from@test.nl", [])
    assert get_connection().send_messages([message]) == 0
    assert OutgoingEmail.objects.count() == 0


@pytest.mark.django_db
def test_urgent_emails_go_first_and_digests_last():
    queue_email("digest", EMAIL_PRIORITY_BULK)
    queue_email("contact form")
    queue_email("reset", EMAIL_PRIORITY_URGENT)

    queue.send_waiting()

    assert delivered() == ["reset", "contact form", "digest"]


def test_priorities_of_the_emails():
    assert ResetPasswordEmail.email_priority == EMAIL_PRIORITY_URGENT
    assert EmailPendingVerificationEmail.email_priority == EMAIL_PRIORITY_URGENT
    assert ChangeEmailConfirmationEmail.email_priority == EMAIL_PRIORITY_URGENT
    assert WorkspaceInvitationEmail.email_priority == EMAIL_PRIORITY_NORMAL
    assert NotificationsSummaryEmail.email_priority == EMAIL_PRIORITY_BULK


@pytest.mark.django_db
def test_limit_counts_emails_and_not_batches(settings):
    settings.MAX_EMAILS_PER_MINUTE = 3
    with freeze_time(NOW) as clock:
        for i in range(5):
            queue_email(f"reset {i}", EMAIL_PRIORITY_URGENT)

        assert queue.send_waiting() is None  # 60 seconds: left to the periodic task.
        assert len(mail.outbox) == 3

        clock.tick(59)
        assert queue.send_waiting() == pytest.approx(1)
        assert len(mail.outbox) == 3

        clock.tick(1)
        queue.send_waiting()
        assert len(mail.outbox) == 5


@pytest.mark.django_db
@pytest.mark.parametrize("limit", [1, 5, 50, 90])
def test_digests_use_the_whole_limit_without_going_over_it(settings, limit):
    settings.MAX_EMAILS_PER_MINUTE = limit
    with freeze_time(NOW) as clock:
        for i in range(limit * 2 + 5):
            queue_email(f"digest {i}", EMAIL_PRIORITY_BULK)

        sent_at = []
        now = 0
        while now < 120:
            wait = queue.send_waiting()
            sent_at += [now] * (len(mail.outbox) - len(sent_at))
            wait = 1 if wait is None else wait + 0.001
            clock.tick(wait)
            now += wait

    busiest = max(sum(s <= at < s + 60 for at in sent_at) for s in sent_at)
    assert busiest <= limit
    assert len(sent_at) >= limit * 2 * 0.95


@pytest.mark.django_db
def test_password_reset_does_not_wait_for_the_digests(settings):
    settings.MAX_EMAILS_PER_MINUTE = 50
    with freeze_time(NOW) as clock:
        for i in range(200):
            queue_email(f"digest {i}", EMAIL_PRIORITY_BULK)
        for _ in range(90):
            queue.send_waiting()
            clock.tick(1)

        queue_email("reset", EMAIL_PRIORITY_URGENT)
        for waited in range(60):
            queue.send_waiting()
            if "reset" in delivered():
                break
            clock.tick(1)

    assert waited <= 6


@pytest.mark.django_db(transaction=True)
def test_workers_share_the_limit_and_send_nothing_twice(settings):
    settings.MAX_EMAILS_PER_MINUTE = 20
    for i in range(40):
        queue_email(f"reset {i}", EMAIL_PRIORITY_URGENT)

    def work():
        try:
            for _ in range(5):
                queue.send_waiting()
        finally:
            connection.close()

    threads = [threading.Thread(target=work) for _ in range(4)]
    [thread.start() for thread in threads]
    [thread.join() for thread in threads]

    assert len(mail.outbox) == 20
    assert max(Counter(delivered()).values()) == 1


@pytest.mark.django_db
def test_unreachable_mail_server_is_left_alone_and_costs_no_attempts(mail_server):
    mail_server.open_error = ConnectionRefusedError()
    with freeze_time(NOW) as clock:
        for i in range(3):
            queue_email(f"reset {i}")

        assert queue.send_waiting() == pytest.approx(30)
        assert mail_server.opened == 1
        # New emails don't make a worker connect again before the pause is over.
        queue_email("reset 3")
        queue.send_waiting()
        assert mail_server.opened == 1

        for _ in range(12 * 60):  # Down for twelve hours.
            clock.tick(60)
            queue.send_waiting()
        assert mail_server.opened < 200
        assert not OutgoingEmail.objects.exclude(
            status=Status.QUEUED, attempts=0
        ).exists()

        mail_server.open_error = None
        clock.tick(300)
        queue.send_waiting()
    assert delivered() == ["reset 0", "reset 1", "reset 2", "reset 3"]


@pytest.mark.django_db
def test_unreachable_mail_server_for_days_gives_up(mail_server):
    mail_server.open_error = smtplib.SMTPAuthenticationError(535, b"Wrong password")
    with freeze_time(NOW) as clock:
        queue_email("reset")
        clock.tick(timedelta(days=2))
        queue.send_waiting()
        assert OutgoingEmail.objects.get().status == Status.QUEUED

        clock.tick(timedelta(days=2))
        queue.send_waiting()
    email = OutgoingEmail.objects.get()
    assert email.status == Status.FAILED
    assert email.sealed_message == ""


@pytest.mark.django_db
@pytest.mark.parametrize(
    "error",
    [
        smtplib.SMTPDataError(451, b"Too many emails"),
        smtplib.SMTPServerDisconnected("Connection unexpectedly closed"),
        TimeoutError(),
    ],
)
def test_server_that_asks_to_wait_gets_no_other_emails(mail_server, error):
    mail_server.refused = {"first": error}
    with freeze_time(NOW) as clock:
        first = queue_email("first")
        queue_email("second")

        assert queue.send_waiting() == pytest.approx(30)
        assert delivered() == []

        mail_server.refused = {}
        clock.tick(30)
        queue.send_waiting()
        assert delivered() == ["second"]

        clock.tick(30)
        queue.send_waiting()
        assert delivered() == ["second", "first"]
    first.refresh_from_db()
    # An explicit refusal is no attempt. After a broken connection the server may
    # have accepted the email, so that is one.
    assert first.attempts == (1 if isinstance(error, smtplib.SMTPDataError) else 2)


def refused_recipient(address, code=450):
    return smtplib.SMTPRecipientsRefused({address: (code, b"Domain not found")})


def send_for(clock, seconds, step=10, until=None):
    """Runs the queue like the tasks do, returns how long it took."""

    for waited in range(0, seconds + 1, step):
        queue.send_waiting()
        if until and until():
            break
        clock.tick(step)
    return waited


@pytest.mark.django_db
@pytest.mark.parametrize("code", [450, 550])
def test_refused_recipient_does_not_hold_up_other_emails(mail_server, code):
    mail_server.refused = {"bad": refused_recipient("a@bad.nl", code)}
    with freeze_time(NOW) as clock:
        bad = queue_email("bad", EMAIL_PRIORITY_URGENT)
        queue_email("digest", EMAIL_PRIORITY_BULK)
        queue.send_waiting()
        assert delivered() == ["digest"]

        # Not on any of its later attempts either.
        for _ in range(6 * 60):
            clock.tick(60)
            queue.send_waiting()
            assert not cache.get(queue._PAUSED_KEY)
    bad.refresh_from_db()
    assert bad.status == Status.FAILED
    assert bad.attempts == queue.MAX_ATTEMPTS


@pytest.mark.django_db
def test_many_refused_recipients_delay_a_password_reset_only_briefly(mail_server):
    mail_server.refused = {
        f"bad {i}": refused_recipient(f"a@bad{i}.nl") for i in range(6)
    }
    with freeze_time(NOW) as clock:
        for i in range(6):
            queue_email(f"bad {i}", EMAIL_PRIORITY_URGENT)
        send_for(clock, 60 * 60)

        queue_email("reset", EMAIL_PRIORITY_URGENT)
        waited = send_for(clock, 7200, until=lambda: "reset" in delivered())
    # The longest pause, the reset is the first email after it.
    assert waited <= 300


@pytest.mark.django_db
def test_several_refused_recipients_in_a_row_mean_the_server_is_in_trouble(mail_server):
    mail_server.refused = {
        f"mail {i}": refused_recipient(f"a@b{i}.nl") for i in range(4)
    }
    with freeze_time(NOW):
        for i in range(4):
            queue_email(f"mail {i}")
        assert queue.send_waiting() == pytest.approx(30)
    # The fourth wasn't tried, and the other three don't pay for it.
    assert set(OutgoingEmail.objects.values_list("attempts", flat=True)) == {0}
    assert OutgoingEmail.objects.filter(last_attempt_at=None).count() == 1


@pytest.mark.django_db
def test_success_or_the_same_recipient_does_not_add_up_to_server_trouble(mail_server):
    mail_server.refused = {
        "bad 1": refused_recipient("a@b1.nl"),
        "bad 2": refused_recipient("a@b2.nl"),
        "bad 3": refused_recipient("a@b3.nl"),
        "same 1": refused_recipient("a@b3.nl"),
        "same 2": refused_recipient("a@b3.nl"),
    }
    with freeze_time(NOW):
        for subject in ("bad 1", "bad 2", "good", "bad 3", "same 1", "same 2", "last"):
            queue_email(subject)
        queue.send_waiting()
    assert delivered() == ["good", "last"]


@pytest.mark.django_db
@pytest.mark.parametrize(
    "error",
    [
        smtplib.SMTPDataError(451, b"Quota used up"),
        smtplib.SMTPSenderRefused(550, b"Domain not verified", "from@test.nl"),
        smtplib.SMTPRecipientsRefused({"to@test.nl": (421, b"Closing")}),
    ],
)
def test_server_that_refuses_everything_for_two_days_loses_nothing(mail_server, error):
    subjects = {f"mail {i}" for i in range(3)}
    mail_server.refused = dict.fromkeys(subjects, error)
    with freeze_time(NOW) as clock:
        for subject in sorted(subjects):
            queue_email(subject)
        for _ in range(48 * 12):
            queue.send_waiting()
            clock.tick(300)
        assert set(OutgoingEmail.objects.values_list("status", "attempts")) == {
            (Status.QUEUED, 0)
        }

        mail_server.refused = {}
        send_for(clock, 30 * 60, step=60)
    assert set(delivered()) == subjects


@pytest.mark.django_db
def test_email_that_only_the_server_refuses_does_not_block_the_others(mail_server):
    mail_server.refused = {"bad": smtplib.SMTPDataError(451, b"Not this one")}
    with freeze_time(NOW) as clock:
        queue_email("bad", EMAIL_PRIORITY_URGENT)
        send_for(clock, 24 * 3600, step=60)
        queue_email("reset", EMAIL_PRIORITY_URGENT)
        waited = send_for(clock, 3600, until=lambda: delivered() == ["reset"])
    assert waited <= 300


@pytest.mark.django_db
@pytest.mark.parametrize("claimed", [False, True])
def test_emails_older_than_three_days_are_never_sent(claimed):
    with freeze_time(NOW) as clock:
        email = queue_email("reset")
        if claimed:
            assert queue._claim_next()[0]
        clock.tick(timedelta(days=3, seconds=1))
        queue_email("new")
        queue.send_waiting()
    assert delivered() == ["new"]
    email.refresh_from_db()
    assert email.status == Status.FAILED
    assert email.sealed_message == ""


@pytest.mark.django_db
@pytest.mark.parametrize("step,attempts", [("mail", 0), ("data", 1)])
def test_broken_connection_counts_only_if_the_email_was_handed_over(
    settings, step, attempts
):
    settings.CELERY_EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"

    class FakeSMTP(smtplib.SMTP):
        def __init__(self, *args, **kwargs):
            super().__init__()
            self.sock = MagicMock()
            self.esmtp_features = {}

        def ehlo_or_helo_if_needed(self):
            pass

        def docmd(self, cmd, args=""):
            return 221, b""

        def _reply(self, name):
            if name == step:
                raise smtplib.SMTPServerDisconnected("Connection unexpectedly closed")
            return 250, b"ok"

        def mail(self, *args):
            return self._reply("mail")

        def rcpt(self, *args):
            return 250, b"ok"

        def data(self, message):
            return self._reply("data")

    email = queue_email("reset")
    smtp_backend = "django.core.mail.backends.smtp.EmailBackend.connection_class"
    with patch(smtp_backend, FakeSMTP):
        queue.send_waiting()
    email.refresh_from_db()
    assert (email.status, email.attempts) == (Status.QUEUED, attempts)
    assert "unexpectedly closed" in email.last_error


@pytest.mark.django_db
def test_refused_email_is_retried_a_few_times_and_holds_up_nothing(mail_server):
    mail_server.refused = {
        "bad": smtplib.SMTPRecipientsRefused({"to@test.nl": (550, b"Unknown user")})
    }
    with freeze_time(NOW) as clock:
        bad = queue_email("bad")
        queue_email("good")
        queue.send_waiting()
        assert delivered() == ["good"]

        attempts = 0
        with patch.object(queue, "_send", wraps=queue._send) as send:
            for _ in range(24 * 60):
                clock.tick(60)
                queue.send_waiting()
            attempts = send.call_count

        bad.refresh_from_db()
    assert attempts + 1 == queue.MAX_ATTEMPTS == bad.attempts
    assert bad.status == Status.FAILED
    assert bad.sealed_message == ""
    assert "Unknown user" in bad.last_error


@pytest.mark.django_db
def test_every_attempt_has_the_same_message_id(mail_server):
    email = queue_email("reset")
    seen = []

    def send(connection, email):
        message = queue._SEALER.unseal(email.sealed_message)
        seen.append(message)
        raise TimeoutError()

    with freeze_time(NOW) as clock, patch.object(queue, "_send", side_effect=send):
        OutgoingEmail.objects.update(next_attempt_at=NOW)
        for _ in range(10):
            queue.send_waiting()
            clock.tick(60)

    assert len(seen) > 1
    assert "Message-ID" in seen[0]
    assert len(set(seen)) == 1
    email.refresh_from_db()
    assert email.status == Status.QUEUED


@pytest.mark.django_db
def test_email_of_a_stopped_worker_is_sent_again_but_not_too_soon():
    with freeze_time(NOW) as clock:
        email = queue_email("reset")
        claimed, _ = queue._claim_next()
        assert claimed.id == email.id  # And here the worker is killed.

        clock.tick(timedelta(minutes=4))
        queue.send_waiting()
        assert delivered() == []

        clock.tick(timedelta(minutes=1))
        queue.send_waiting()
        assert delivered() == ["reset"]


@pytest.mark.django_db
def test_email_that_stops_every_worker_is_given_up_on():
    with freeze_time(NOW) as clock:
        queue_email("reset")
        for _ in range(queue.MAX_ATTEMPTS):
            assert queue._claim_next()[0]
            clock.tick(timedelta(minutes=5))
        assert queue._claim_next() == (None, None)
    assert OutgoingEmail.objects.get().status == Status.FAILED


@pytest.mark.django_db
def test_sending_stops_after_a_slice_so_that_other_tasks_can_run():
    for i in range(3):
        queue_email(f"reset {i}")
    with patch.object(queue, "SLICE_SECONDS", 0):
        assert queue.send_waiting() == 0
    assert len(mail.outbox) == 1


@pytest.mark.django_db
def test_many_emails_start_one_task(mail_server, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        for i in range(20):
            queue_email(f"reset {i}")
    assert mail_server.wake_up.call_count == 1

    # A task that runs later doesn't hold up an email that can go now.
    cache.clear()
    queue.wake_up(50)
    queue.wake_up(0)
    queue.wake_up(20)
    assert [c.kwargs["countdown"] for c in mail_server.wake_up.call_args_list[1:]] == [
        50,
        None,
    ]


@pytest.mark.django_db
def test_email_after_the_task_started_starts_another_task(mail_server):
    queue.wake_up()
    queue.send_waiting()
    queue.wake_up()
    assert mail_server.wake_up.call_count == 2


@pytest.mark.django_db
def test_sending_does_not_fail_when_redis_is_unavailable(
    mail_server, django_capture_on_commit_callbacks
):
    mail_server.wake_up.side_effect = ConnectionError()
    with django_capture_on_commit_callbacks(execute=True):
        queue_email("reset")
    assert OutgoingEmail.objects.count() == 1


@pytest.mark.django_db
def test_old_rows_are_removed():
    with freeze_time(NOW) as clock:
        queue_email("sent")
        queue.send_waiting()
        failed = queue_email("failed")
        OutgoingEmail.objects.filter(id=failed.id).update(status=Status.FAILED)

        clock.tick(timedelta(hours=2))
        queue.send_waiting()
        assert OutgoingEmail.objects.get().id == failed.id

        clock.tick(timedelta(days=7))
        queue.send_waiting()
        assert not OutgoingEmail.objects.exists()


def old_message(subject):
    return {
        "subject": subject,
        "body": "Body",
        "from_email": "from@test.nl",
        "to": ["to@test.nl"],
        "bcc": [],
        "attachments": [],
        "headers": {},
        "cc": [],
        "reply_to": [],
        "alternatives": [["<b>HTML</b>", "text/html"]],
    }


@pytest.mark.django_db
def test_tasks_queued_by_the_previous_version_are_put_in_the_queue():
    task = app.tasks["djcelery_email_send_multiple"]
    assert task.name == queue_emails_of_previous_version.name
    assert task.rate_limit is None

    task.run([old_message("one"), old_message("two")], {"fail_silently": False})
    task.run(old_message("three"))
    assert mail.outbox == []

    queue.send_waiting()
    assert delivered() == ["one", "two", "three"]


def test_tasks_of_the_previous_version_wait_for_the_migration():
    with (
        patch.object(queue, "queue_messages", side_effect=OperationalError()),
        patch.object(
            queue_emails_of_previous_version, "retry", return_value=Retry()
        ) as retry,
        pytest.raises(Retry),
    ):
        queue_emails_of_previous_version.run([old_message("one")])
    assert retry.call_args.kwargs["countdown"] == 30


@pytest.mark.django_db(transaction=True)
def test_digest_is_stored_together_with_the_sent_mark(data_fixture):
    frequency = UserProfile.EmailNotificationFrequencyOptions.INSTANT
    user = data_fixture.create_user(email_notification_frequency=frequency)
    recipient = NotificationHandler.create_direct_notification_for_users(
        notification_type="workspace_invitation_created",
        recipients=[user],
        data={
            "invitation_id": 1,
            "invited_to_workspace_id": 1,
            "invited_to_workspace_name": "Test",
        },
        sender=user,
    )[0]
    NotificationRecipient.objects.filter(id=recipient.id).update(
        email_scheduled=True, queued=False
    )

    def send_digests():
        NotificationHandler.send_unread_notifications_by_email_to_users_matching_filters(
            Q(profile__email_notification_frequency=frequency)
        )

    with pytest.raises(RuntimeError), transaction.atomic():
        send_digests()
        assert OutgoingEmail.objects.count() == 1
        raise RuntimeError("The worker stops here.")
    recipient.refresh_from_db()
    assert recipient.email_scheduled is True
    assert OutgoingEmail.objects.count() == 0

    send_digests()
    recipient.refresh_from_db()
    assert recipient.email_scheduled is False
    assert OutgoingEmail.objects.get().priority == EMAIL_PRIORITY_BULK


def test_slow_mail_server_gets_more_time_than_a_silent_one(settings):
    smtp = MagicMock(spec=smtplib.SMTP)
    smtp.sock = MagicMock()
    with patch.object(queue, "get_connection") as get:
        get.return_value.connection = smtp
        queue._open_mail_connection()
    assert get.call_args.kwargs["timeout"] == queue.CONNECT_TIMEOUT_SECONDS
    smtp.sock.settimeout.assert_called_once_with(settings.EMAIL_TIMEOUT)
