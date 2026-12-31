from rest_framework import serializers

from arabase.labib.passes import MAX_LENGTH


class LabibEnterSerializer(serializers.Serializer):
    labib_pass = serializers.CharField(
        max_length=MAX_LENGTH, help_text="The pass Labib's server signed."
    )
    query = serializers.CharField(
        required=False,
        allow_null=True,
        max_length=4096,
        help_text="The query string of Labib's sign-in request, to connect it.",
    )
    switch = serializers.BooleanField(
        default=False, help_text="The person said yes to `ask: switch`."
    )


class LabibEnteredSerializer(serializers.Serializer):
    ask = serializers.ChoiceField(
        choices=("sign_in", "switch"),
        allow_null=True,
        help_text="What the person has to do before the pass can be used. "
        "`sign_in`: sign in to their Jadawel account once. `switch`: agree to leave "
        "the other account the browser is signed in to.",
    )
    email = serializers.CharField(allow_blank=True)
    session = serializers.DictField(
        allow_null=True, help_text="As a sign-in answers. Null when nothing changed."
    )
    redirect_url = serializers.CharField(allow_null=True)


class LabibInfoSerializer(serializers.Serializer):
    sign_in_url = serializers.CharField(
        allow_null=True,
        help_text="Where signing in with Labib starts. Null when it is off.",
    )
