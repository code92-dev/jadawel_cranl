class ValuesChangedSinceAction(Exception):
    """
    Raised when an undo or redo would put back a whole list, like the columns of a
    table, that was changed after the action. Continuing would throw away that change.
    """

    def __init__(self):
        super().__init__(
            "This cannot be undone or redone because the list was changed since."
        )
