class InvalidDashboardFilterValue(Exception):
    """Raised when a viewer sends a value its filter cannot read."""


class DashboardFilterNotApplied(Exception):
    """
    Raised when a viewer sets a filter that is linked to a widget, but whose link cannot
    be used now or by them. It carries no reason: that could name a hidden field.
    """
