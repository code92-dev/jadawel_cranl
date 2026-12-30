class PageAppError(Exception):
    """A refusal a page can act on.

    :param code: One of the codes in the page's runtime contract.
    :param reason: A more exact reason, for the sentence shown to the person.
    :param fields: Messages by field name. Only names the caller already sent or
        may see: a hidden field is reported exactly like one that does not exist.
    :param current: The row as it is now, for a conflict.
    """

    def __init__(self, code, reason=None, fields=None, current=None):
        self.code = code
        self.reason = reason
        self.fields = fields
        self.current = current
        super().__init__(reason or code)


class InvalidPageAppManifest(Exception):
    """The requested manifest cannot be stored; the message says why."""


class PageAppApprovalRefused(Exception):
    """The request changed since it was shown, or the person lacks a right."""

    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)
