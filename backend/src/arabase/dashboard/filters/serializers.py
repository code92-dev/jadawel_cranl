from rest_framework import serializers


class DispatchFiltersSerializer(serializers.Serializer):
    """Documents the optional body of the endpoints that dispatch a dashboard's data
    source. `read_viewer_filters` reads it."""

    filters = serializers.DictField(
        child=serializers.JSONField(),
        required=False,
        help_text="What the viewer picked, by filter widget id. A choice takes a list "
        "of names, a text or a single number or date a string, and a range "
        '`{"from": ..., "to": ...}` of which one side may be left out. Dates are '
        "written like 2026-12-30.",
    )
    timezone = serializers.CharField(
        required=False,
        help_text="The viewer's timezone, such as Asia/Riyadh. Days start in it for "
        "date fields that don't set a timezone of their own.",
    )
