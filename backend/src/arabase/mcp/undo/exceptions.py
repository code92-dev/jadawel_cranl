from enum import StrEnum


class UndoRefusal(StrEnum):
    """Why a change wasn't undone or redone, or never can be."""

    NOT_TRACKED = "not_tracked"
    PROTECTED = "protected"
    NEEDS_APPROVAL = "needs_approval"
    CHANGED_SINCE = "changed_since"
    MISSING = "missing"
    NO_PERMISSION = "no_permission"
    TOOL_NOT_ALLOWED = "tool_not_allowed"
    BUSY = "busy"
    FAILED = "failed"


# Fixed texts: they never carry a name, a value or an exception's text, because the
# reader is a model that may not see everything the change touched.
UNDO_REFUSAL_MESSAGES: dict[UndoRefusal, str] = {
    UndoRefusal.NOT_TRACKED: "No undo information is kept for this kind of change.",
    UndoRefusal.PROTECTED: (
        "It touches data that is protected on this connection, so earlier values are "
        "neither kept nor put back."
    ),
    UndoRefusal.NEEDS_APPROVAL: (
        "It concerns a page with approved or pending protected data. The user decides "
        "about that page in Jadawel."
    ),
    UndoRefusal.CHANGED_SINCE: (
        "The same data was changed afterwards, and this would overwrite or remove "
        "that newer work."
    ),
    UndoRefusal.MISSING: (
        "What was changed no longer exists, or this user can't see it any more."
    ),
    UndoRefusal.NO_PERMISSION: "The user doesn't have the permission for it any more.",
    UndoRefusal.TOOL_NOT_ALLOWED: (
        "This connection may no longer make this kind of change. The user can allow it "
        "again, or undo it in the settings of Jadawel."
    ),
    UndoRefusal.BUSY: (
        "Something else is changing the same data right now. Try again in a moment."
    ),
    UndoRefusal.FAILED: "It could not be done. Everything was left as it was.",
}


class UndoRefused(Exception):
    """Raised to leave a change as it is, for a reason that is safe to report."""

    def __init__(self, reason: UndoRefusal):
        super().__init__(reason.value)
        self.reason = reason

    @property
    def message(self) -> str:
        return UNDO_REFUSAL_MESSAGES[self.reason]
