from django.core.mail.backends.base import BaseEmailBackend

from arabase.outgoing_email.queue import queue_messages


class QueuedEmailBackend(BaseEmailBackend):
    """
    Puts emails in the queue instead of sending them. A worker sends them through
    `settings.CELERY_EMAIL_BACKEND`.
    """

    def __init__(self, fail_silently=False, **kwargs):
        super().__init__(fail_silently=fail_silently)

    def send_messages(self, email_messages):
        try:
            return queue_messages(email_messages)
        except Exception:
            if not self.fail_silently:
                raise
            return 0
