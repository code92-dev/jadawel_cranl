"""The queue of outgoing emails.

Emails wait in PostgreSQL rather than in the Celery queue, so a restart loses none
of them, the most urgent one always goes first, and a waiting email takes no place
in a worker. `arabase.tasks.send_waiting_emails` runs for about a second at a time
and only when an email may be sent, so other tasks run in between.

`settings.MAX_EMAILS_PER_MINUTE` holds for all workers together: whoever wants to
send first takes a PostgreSQL lock and counts the emails of the last minute.
"""

import json
import math
import smtplib
import time
from datetime import datetime, timedelta
from typing import Iterable, Optional, Union

from django.conf import settings
from django.core.cache import cache
from django.core.mail import DNS_NAME, EmailMessage, get_connection, make_msgid
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection as db_connection
from django.db import transaction
from django.db.models import F, Q, Value
from django.db.models.functions import Concat, Left
from django.utils import timezone

# Sets the defaults of the `CELERY_EMAIL_*` settings that the helpers below read.
import djcelery_email.conf  # noqa: F401
from djcelery_email.utils import dict_to_email, email_to_dict
from loguru import logger

from arabase.outgoing_email.models import OutgoingEmail
from arabase.sealing import Sealer
from jadawel.core.emails import EMAIL_PRIORITY_NORMAL, EMAIL_PRIORITY_URGENT

Status = OutgoingEmail.Status

# How long one task may keep sending before it lets other tasks run.
SLICE_SECONDS = 1
# Connecting to a mail server that doesn't answer keeps a worker busy for this long.
CONNECT_TIMEOUT_SECONDS = 10

# How long an email waits after each failed attempt. It's given up on when the
# attempt after the last wait fails as well.
RETRY_DELAYS_SECONDS = (60, 5 * 60, 15 * 60, 60 * 60, 3 * 60 * 60)
MAX_ATTEMPTS = len(RETRY_DELAYS_SECONDS) + 1

# While the mail server is in trouble nothing is sent, starting with the first number
# of seconds and doubling up to the second.
PAUSE_SECONDS = (30, 300)
# So many different recipients refused in a row means that the server is in trouble.
REFUSED_RECIPIENTS_IN_A_ROW = 3
# How long an email waits that was refused because of the server. The wait is as long
# as the email is old, within these bounds, so that one which only looks like server
# trouble doesn't keep pausing the others. This isn't an attempt of the email.
SERVER_REFUSAL_DELAY_SECONDS = (60, 15 * 60)

# No email is sent later than this, whatever the reason that it had to wait.
GIVE_UP_AFTER = timedelta(days=3)

# `send_waiting_emails` is killed after `SENDING_TIME_LIMIT_SECONDS`, so an email that
# is still being sent after this time belonged to a worker that is gone.
ABANDONED_AFTER = timedelta(minutes=5)

KEEP_SENT_FOR = timedelta(hours=1)
KEEP_FAILED_FOR = timedelta(days=7)

# The periodic task looks every minute, so only shorter waits need their own task.
PERIODIC_CHECK_SECONDS = 60
WAKE_UP_LOST_AFTER_SECONDS = 10

_ADVISORY_LOCK_ID = 7_203_114_902
_SEALER = Sealer("arabase.outgoing_email", "message")
_WAKE_UP_KEY = "arabase:outgoing_email:wake_up_at"
_PAUSED_KEY = "arabase:outgoing_email:paused_until"
_TROUBLE_KEY = "arabase:outgoing_email:server_failures"
_REFUSED_KEY = "arabase:outgoing_email:refused_recipients"


def queue_messages(messages: Iterable[Union[EmailMessage, dict]]) -> int:
    """
    Stores the messages, which are sent once the current transaction is committed.

    :param messages: Email messages, or the dicts the previous version queued.
    :return: The number of queued emails.
    """

    rows = []
    for message in messages or []:
        priority = getattr(message, "email_priority", EMAIL_PRIORITY_NORMAL)
        data = dict(email_to_dict(message))
        if not (data["to"] or data.get("cc") or data.get("bcc")):
            continue
        headers = dict(data.get("headers") or {})
        # The same id on every attempt lets the receiving side recognise a repeat.
        if not any(name.lower() == "message-id" for name in headers):
            headers["Message-ID"] = make_msgid(domain=DNS_NAME.get_fqdn())
        data["headers"] = headers
        rows.append(
            OutgoingEmail(
                priority=priority,
                sealed_message=_SEALER.seal(json.dumps(data, cls=DjangoJSONEncoder)),
            )
        )

    if rows:
        OutgoingEmail.objects.bulk_create(rows, batch_size=500)
        transaction.on_commit(wake_up)
    return len(rows)


def wake_up(delay: float = 0):
    """
    Makes sure that `send_waiting_emails` runs in `delay` seconds. Does nothing if it
    already runs earlier, so any number of new emails results in one waiting task.
    """

    from arabase.tasks import send_waiting_emails

    now = time.time()
    try:
        planned = cache.get(_WAKE_UP_KEY)
        if planned and now - WAKE_UP_LOST_AFTER_SECONDS < planned <= now + delay:
            return
        cache.set(_WAKE_UP_KEY, now + delay, delay + WAKE_UP_LOST_AFTER_SECONDS)
        send_waiting_emails.apply_async(countdown=delay or None)
    except Exception:
        # The email is stored, so the periodic task sends it. That is no reason to
        # fail the request which sent it.
        logger.exception("Could not start sending the queued emails right away.")


def send_waiting() -> Optional[float]:
    """
    Sends the emails that are due, for about `SLICE_SECONDS`.

    :return: In how many seconds this should be called again, or None if that can
        wait for the periodic task.
    """

    planned = cache.get(_WAKE_UP_KEY)
    if planned and planned <= time.time():
        # From here on a new email needs a new task, this one may not see it anymore.
        cache.delete(_WAKE_UP_KEY)

    paused_for = (cache.get(_PAUSED_KEY) or 0) - time.time()
    if paused_for > 0:
        return _soon(paused_for)

    stop_at = time.monotonic() + SLICE_SECONDS
    mail_connection = None
    try:
        while True:
            email, wait = _claim_next()
            if email is None:
                if wait is None:
                    _purge()
                return _soon(wait)

            if mail_connection is None:
                try:
                    mail_connection = _open_mail_connection()
                except Exception as error:
                    _hand_back(email)
                    return _soon(_pause(error))

            try:
                _send(mail_connection, email)
            except Exception as error:
                server_trouble = _is_server_trouble(error)
                if server_trouble and not _may_be_accepted(mail_connection, error):
                    _wait_for_server(email, error)
                else:
                    _retry_later(email, error)
                    if isinstance(error, smtplib.SMTPRecipientsRefused):
                        server_trouble = _too_many_refused(email, error)
                # Its state is unknown, the next email gets a new one.
                _close(mail_connection)
                mail_connection = None
                if server_trouble:
                    return _soon(_pause(error))
            else:
                OutgoingEmail.objects.filter(id=email.id).update(
                    status=Status.SENT, sealed_message="", last_error=""
                )
                cache.delete_many([_TROUBLE_KEY, _REFUSED_KEY])

            if time.monotonic() >= stop_at:
                return 0
    finally:
        _close(mail_connection)


def _soon(wait: Optional[float]) -> Optional[float]:
    return wait if wait is not None and wait < PERIODIC_CHECK_SECONDS else None


def _claim_next() -> tuple[Optional[OutgoingEmail], Optional[float]]:
    """
    Marks the next email as being sent, before anything goes to the mail server, so
    that no other worker sends it too and a crash counts as an attempt.

    :return: The email, or None and the number of seconds until it may be sent. Both
        are None when no email is due.
    """

    with transaction.atomic():
        with db_connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [_ADVISORY_LOCK_ID])
        now = timezone.now()

        given_up = OutgoingEmail.objects.filter(
            status__in=(Status.QUEUED, Status.SENDING),
            created_on__lt=now - GIVE_UP_AFTER,
        ).exclude(status=Status.SENDING, last_attempt_at__gt=now - ABANDONED_AFTER)
        count = given_up.update(
            status=Status.FAILED,
            sealed_message="",
            last_error=Concat(Value("Not sent within days. "), Left("last_error", 450)),
        )
        if count:
            logger.error("Gave up on {} emails that waited for days.", count)

        abandoned = Q(status=Status.SENDING, last_attempt_at__lte=now - ABANDONED_AFTER)
        OutgoingEmail.objects.filter(abandoned, attempts__gte=MAX_ATTEMPTS).update(
            status=Status.FAILED,
            sealed_message="",
            last_error="The worker stopped during every attempt.",
        )

        email = (
            OutgoingEmail.objects.filter(
                Q(status=Status.QUEUED, next_attempt_at__lte=now) | abandoned
            )
            # A new email goes before the ones that already failed.
            .order_by("priority", F("last_attempt_at").asc(nulls_first=True), "id")
            .first()
        )
        if email is None:
            return None, None

        wait = _seconds_until_allowed(email.priority, now)
        if wait > 0:
            return None, wait

        email.previous_attempt_at = email.last_attempt_at
        email.status = Status.SENDING
        email.attempts += 1
        email.last_attempt_at = now
        email.save(update_fields=["status", "attempts", "last_attempt_at"])
        return email, None


def _seconds_until_allowed(priority: int, now: datetime) -> float:
    """
    An email may go out if fewer than the limit did in the last 60 seconds. Emails
    that aren't urgent are also spread over the minute, in groups of about five
    seconds. Otherwise the first seconds of a digest would use up the whole minute
    and a password reset would have to wait for the next one.
    """

    limit = settings.MAX_EMAILS_PER_MINUTE
    if limit <= 0:
        return 0

    windows = [(limit, 60)]
    if priority > EMAIL_PRIORITY_URGENT:
        group = math.ceil(limit * 5 / 60)
        windows.append((group, group * 60 / limit))

    wait = 0
    for allowed, seconds in windows:
        # The email that has to leave the window before another one fits in it.
        blocking = (
            OutgoingEmail.objects.filter(
                last_attempt_at__gt=now - timedelta(seconds=seconds)
            )
            .order_by("-last_attempt_at")
            .values_list("last_attempt_at", flat=True)[allowed - 1 : allowed]
        )
        for attempted_at in blocking:
            wait = max(wait, seconds - (now - attempted_at).total_seconds())
    return wait


def _open_mail_connection():
    mail_connection = get_connection(
        backend=settings.CELERY_EMAIL_BACKEND, timeout=CONNECT_TIMEOUT_SECONDS
    )
    mail_connection.open()
    smtp = getattr(mail_connection, "connection", None)
    if isinstance(smtp, smtplib.SMTP) and smtp.sock:
        # A server that is slow to accept a message may still deliver it, and a second
        # attempt would then deliver it twice.
        smtp.sock.settimeout(settings.EMAIL_TIMEOUT)
        _note_when_content_is_sent(smtp)
    return mail_connection


def _note_when_content_is_sent(smtp: smtplib.SMTP):
    send_content = smtp.data

    def data(message):
        smtp.content_sent = True
        return send_content(message)

    smtp.data = data


def _close(mail_connection):
    if mail_connection is not None:
        try:
            mail_connection.close()
        except Exception:
            logger.debug("Could not close the connection to the mail server.")


def _send(mail_connection, email: OutgoingEmail):
    message = _SEALER.unseal(email.sealed_message)
    if message is None:
        raise ValueError("The email was stored under another SECRET_KEY.")
    smtp = getattr(mail_connection, "connection", None)
    if isinstance(smtp, smtplib.SMTP):
        smtp.content_sent = False
    mail_connection.send_messages([dict_to_email(json.loads(message))])


def _is_server_trouble(error: Exception) -> bool:
    """
    Whether other emails would fail too: the connection broke, or the server refused
    for a reason other than the recipient. 421 means that it closes the connection.
    """

    if isinstance(error, smtplib.SMTPRecipientsRefused):
        return any(code == 421 for code, _ in error.recipients.values())
    return isinstance(error, OSError)


def _may_be_accepted(mail_connection, error: Exception) -> bool:
    """
    Whether the server may deliver the email despite the error. That has to count as
    an attempt, or a server that never confirms would deliver it for days.
    """

    if isinstance(
        error, (smtplib.SMTPResponseException, smtplib.SMTPRecipientsRefused)
    ):
        return False
    smtp = getattr(mail_connection, "connection", None)
    return getattr(smtp, "content_sent", True)


def _too_many_refused(
    email: OutgoingEmail, error: smtplib.SMTPRecipientsRefused
) -> bool:
    """
    Remembers the refused recipient until an email is sent. Once there are several,
    the server is in trouble, and those that it refused for now get their attempt back.
    """

    refused = cache.get(_REFUSED_KEY) or {}
    temporary = all(code < 500 for code, _ in error.recipients.values())
    refused[min(error.recipients)] = (email.id, temporary)
    if len(refused) < REFUSED_RECIPIENTS_IN_A_ROW:
        cache.set(_REFUSED_KEY, refused, 60 * 60)
        return False

    cache.delete(_REFUSED_KEY)
    ids = [email_id for email_id, temporary in refused.values() if temporary]
    for refused_email in OutgoingEmail.objects.filter(id__in=ids, status=Status.QUEUED):
        _wait_for_server(refused_email, error)
    return True


def _pause(error: Exception) -> float:
    failures = (cache.get(_TROUBLE_KEY) or 0) + 1
    first, longest = PAUSE_SECONDS
    seconds = min(first * 2 ** min(failures - 1, 10), longest)
    cache.set(_TROUBLE_KEY, failures, 60 * 60)
    cache.set(_PAUSED_KEY, time.time() + seconds, seconds)
    logger.warning(
        "The mail server can't take emails, trying again in {} seconds: {!r}",
        seconds,
        error,
    )
    return seconds


def _hand_back(email: OutgoingEmail):
    """The mail server never saw the email, so this wasn't an attempt."""

    OutgoingEmail.objects.filter(id=email.id).update(
        status=Status.QUEUED,
        attempts=email.attempts - 1,
        last_attempt_at=email.previous_attempt_at,
    )


def _wait_for_server(email: OutgoingEmail, error: Exception):
    """The mail server refused because of itself, so this wasn't an attempt either."""

    now = timezone.now()
    shortest, longest = SERVER_REFUSAL_DELAY_SECONDS
    age = (now - email.created_on).total_seconds()
    OutgoingEmail.objects.filter(id=email.id).update(
        status=Status.QUEUED,
        attempts=email.attempts - 1,
        next_attempt_at=now + timedelta(seconds=min(max(age, shortest), longest)),
        last_error=repr(error)[:500],
    )


def _retry_later(email: OutgoingEmail, error: Exception):
    description = repr(error)[:500]
    if email.attempts >= MAX_ATTEMPTS:
        logger.error(
            "Gave up on email {} after {} attempts: {}",
            email.id,
            email.attempts,
            description,
        )
        OutgoingEmail.objects.filter(id=email.id).update(
            status=Status.FAILED, sealed_message="", last_error=description
        )
        return

    delay = RETRY_DELAYS_SECONDS[email.attempts - 1]
    logger.warning(
        "Email {} was not sent, trying again in {} seconds: {}",
        email.id,
        delay,
        description,
    )
    OutgoingEmail.objects.filter(id=email.id).update(
        status=Status.QUEUED,
        next_attempt_at=timezone.now() + timedelta(seconds=delay),
        last_error=description,
    )


def _purge():
    now = timezone.now()
    OutgoingEmail.objects.filter(
        Q(status=Status.SENT, last_attempt_at__lt=now - KEEP_SENT_FOR)
        | Q(status=Status.FAILED, created_on__lt=now - KEEP_FAILED_FOR)
    ).delete()
