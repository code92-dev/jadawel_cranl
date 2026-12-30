from rest_framework import serializers


class ToolNamesField(serializers.ListField):
    child = serializers.CharField(max_length=255)

    def to_internal_value(self, data):
        names = super().to_internal_value(data)
        if len(set(names)) != len(names):
            raise serializers.ValidationError("Tools must be unique.")
        return names


class ConsentSerializer(serializers.Serializer):
    query = serializers.CharField()
    allow = serializers.BooleanField()
    workspace_id = serializers.IntegerField(required=False)
    tools = ToolNamesField(required=False)
    protected_field_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        required=False,
        allow_null=True,
        default=None,
        help_text="The fields to protect in a new connection. Null when the app is "
        "already connected to the workspace, which keeps its protected fields.",
    )
    confirm_empty_policy = serializers.BooleanField(
        default=False,
        help_text="Confirms that the assistant can read every value. Required when "
        "the connection protects no fields.",
    )
    confirm_resume = serializers.BooleanField(
        default=False,
        help_text="Confirms that a paused connection is turned on again.",
    )


class UpdateConnectionSerializer(serializers.Serializer):
    allowed_tools = ToolNamesField(allow_empty=False)


class ToolSerializer(serializers.Serializer):
    name = serializers.CharField(source="type")
    title = serializers.CharField(source="display_title")
    group = serializers.CharField()
    read_only = serializers.BooleanField()
    destructive = serializers.SerializerMethodField()

    def get_destructive(self, tool) -> bool:
        # A tool nobody described might do anything.
        return not tool.read_only and tool.destructive is not False


class ClientSerializer(serializers.Serializer):
    client_name = serializers.CharField()
    verified_host = serializers.CharField(
        allow_null=True,
        help_text="The host that published the app's details, when they came from "
        "one. It says who the app is from, not that it can be trusted.",
    )


class ConsentProtectedFieldSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField(
        allow_null=True,
        help_text="Null when the user can't see the field anymore. The table and "
        "database are then null too.",
    )
    table_name = serializers.CharField(source="table.name", default=None)
    database_name = serializers.CharField(source="database.name", default=None)


class ConsentGrantSerializer(serializers.Serializer):
    allowed_tools = serializers.ListField(child=serializers.CharField())
    protected_field_count = serializers.IntegerField()
    protected_fields = ConsentProtectedFieldSerializer(many=True)
    paused = serializers.BooleanField(
        help_text="The connection was stopped, for example because the user left the "
        "workspace for a while. Allowing the app turns it on again."
    )


class ConsentWorkspaceSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    read_only = serializers.BooleanField(
        help_text="The user is a viewer there, so an app only gets tools that read."
    )
    connection = ConsentGrantSerializer(allow_null=True)


class LegacyEndpointSerializer(serializers.Serializer):
    name = serializers.CharField()
    workspace_name = serializers.CharField(source="workspace.name")


class ConsentInfoSerializer(ClientSerializer):
    redirect_host = serializers.CharField()
    loopback_only = serializers.BooleanField()
    workspaces = ConsentWorkspaceSerializer(many=True)
    tools = ToolSerializer(many=True)
    legacy_endpoint = LegacyEndpointSerializer(allow_null=True)


class ConsentRedirectSerializer(serializers.Serializer):
    redirect_url = serializers.CharField()


class ConnectionSerializer(ClientSerializer):
    id = serializers.IntegerField()
    workspace_id = serializers.IntegerField()
    workspace_name = serializers.CharField()
    read_only = serializers.BooleanField(
        help_text="The user is a viewer there, so the app only has tools that read."
    )
    allowed_tools = serializers.ListField(child=serializers.CharField())
    created = serializers.DateTimeField()
    signed_out = serializers.BooleanField(
        help_text="The app has to sign in again before it can use the connection."
    )
    protected_field_count = serializers.IntegerField()
    lifecycle_status = serializers.CharField()
    safe_reason_code = serializers.CharField()


class ConnectionsSerializer(serializers.Serializer):
    mcp_url = serializers.CharField()
    connections = ConnectionSerializer(many=True)
    tools = ToolSerializer(many=True)
