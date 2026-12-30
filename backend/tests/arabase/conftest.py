from contextlib import contextmanager
from unittest.mock import patch

import pytest


@pytest.fixture
def view_updates(django_capture_on_commit_callbacks):
    """Collects what is sent to open windows, those of the public link included.

    Yields a list of ``(group, payload, ignored web socket id)``, filled when the
    block ends, because nothing may be sent before the change is saved.
    """

    @contextmanager
    def capture():
        sent = []
        with patch("jadawel.ws.registries.broadcast_to_channel_group") as task:
            with django_capture_on_commit_callbacks(execute=True):
                yield sent
                assert not task.delay.called
            sent.extend(call.args[:3] for call in task.delay.call_args_list)

    return capture
