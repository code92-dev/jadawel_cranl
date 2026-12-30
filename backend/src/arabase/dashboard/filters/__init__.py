"""Filters a person viewing a dashboard sets for themselves.

A filter is a widget (:class:`arabase.dashboard.widgets.models.FilterWidget`): an
editor picks its type and, for each widget it changes, the field it reads. A viewer
only ever sends ``{filter widget id: value}``. Which field a value is compared with,
and how, is read from the dashboard on the server, so a viewer cannot filter on
anything an editor did not link. See docs/DASHBOARD_FILTERS.md.
"""
