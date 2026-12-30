from django.db import models


class HTTP_METHOD(models.TextChoices):
    GET = "GET", "GET"
    POST = "POST", "POST"
    PUT = "PUT", "PUT"
    DELETE = "DELETE", "DELETE"
    PATCH = "PATCH", "PATCH"
    HEAD = "HEAD", "HEAD"
    OPTIONS = "OPTIONS", "OPTIONS"


class BODY_TYPE(models.TextChoices):
    JSON = "json", "JSON"
    FORM = "form", "Form Data"
    RAW = "raw", "Raw"
    NONE = "none", "None"


class RESPONSE_BODY_TYPE(models.TextChoices):
    EMPTY = "empty", "Empty"
    JSON = "json", "JSON"
    TEXT = "text", "Text"


DISALLOWED_WORKFLOW_RESPONSE_HEADERS = frozenset(
    {
        "clear-site-data",
        "content-security-policy",
        "set-cookie",
        "strict-transport-security",
    }
)


# Credentials a caller sends with an HTTP trigger request. They are dropped
# before the request reaches the workflow, so they are never stored in its run
# history or sample data.
HTTP_TRIGGER_DROPPED_REQUEST_HEADERS = frozenset(
    {
        "authorization",
        "cookie",
        "proxy-authorization",
    }
)


PERIODIC_INTERVAL_MINUTE = "MINUTE"
PERIODIC_INTERVAL_HOUR = "HOUR"
PERIODIC_INTERVAL_DAY = "DAY"
PERIODIC_INTERVAL_WEEK = "WEEK"
PERIODIC_INTERVAL_MONTH = "MONTH"
PERIODIC_INTERVAL_CHOICES = [
    (PERIODIC_INTERVAL_MINUTE, PERIODIC_INTERVAL_MINUTE),
    (PERIODIC_INTERVAL_HOUR, PERIODIC_INTERVAL_HOUR),
    (PERIODIC_INTERVAL_DAY, PERIODIC_INTERVAL_DAY),
    (PERIODIC_INTERVAL_WEEK, PERIODIC_INTERVAL_WEEK),
    (PERIODIC_INTERVAL_MONTH, PERIODIC_INTERVAL_MONTH),
]
