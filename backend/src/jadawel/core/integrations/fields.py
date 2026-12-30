from rest_framework import serializers


class HasSecretField(serializers.BooleanField):
    """
    A read-only boolean that reports whether a write-only secret is set, without
    disclosing its value. Integration response serializers use it in place of the
    secret itself.
    """

    def __init__(self, secret_field_name: str, **kwargs):
        self.secret_field_name = secret_field_name
        kwargs["read_only"] = True
        kwargs.setdefault(
            "help_text",
            f"Whether the `{secret_field_name}` is set. The value itself is "
            f"write-only and is never returned.",
        )
        super().__init__(**kwargs)

    def get_attribute(self, instance):
        return bool(getattr(instance, self.secret_field_name, None))


class SecretField(serializers.CharField):
    """
    A secret in the request serializer of an integration. Omitted or empty, the stored
    secret is kept. `None` clears it.
    """

    def __init__(self, **kwargs):
        kwargs.setdefault("required", False)
        kwargs.setdefault("allow_blank", True)
        kwargs.setdefault("allow_null", True)
        kwargs.setdefault("max_length", 255)
        super().__init__(**kwargs)

    def get_attribute(self, instance):
        # The validated data is serialized again before it reaches the service. DRF
        # would then turn an omitted value into `None`.
        if self.field_name not in instance:
            raise serializers.SkipField()
        return super().get_attribute(instance)
