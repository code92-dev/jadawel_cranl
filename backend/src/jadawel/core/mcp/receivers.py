from django.db.models.signals import post_delete, pre_delete
from django.dispatch import receiver

from jadawel.core.mcp.models import MCPEndpoint
from jadawel.core.models import WorkspaceUser
from jadawel.core.user.signals import user_password_changed


@receiver(
    post_delete,
    sender=WorkspaceUser,
    dispatch_uid="revoke_mcp_tokens_of_removed_workspace_user",
)
def revoke_mcp_tokens_of_removed_workspace_user(sender, instance, **kwargs):
    """
    Signs the apps of someone who is no longer a member out of the workspace. The
    connection itself stays, so the fields they protected are still protected when
    they come back and connect the app again.
    """

    from jadawel.core.mcp.oauth.tokens import revoke_endpoint_tokens

    for endpoint in MCPEndpoint.objects_and_trash.filter(
        user_id=instance.user_id, workspace_id=instance.workspace_id
    ):
        revoke_endpoint_tokens(endpoint)


@receiver(
    pre_delete,
    sender=MCPEndpoint,
    dispatch_uid="revoke_tokens_of_deleted_mcp_endpoint",
)
def revoke_tokens_of_deleted_mcp_endpoint(sender, instance, **kwargs):
    """
    Revokes an endpoint's tokens however it's deleted, including through a cascade
    when its workspace or user is deleted. The tokens only reference the endpoint in
    their scope, so nothing would delete them otherwise.
    """

    from jadawel.core.mcp.oauth.tokens import revoke_endpoint_tokens

    revoke_endpoint_tokens(instance)


@receiver(
    user_password_changed, dispatch_uid="revoke_mcp_oauth_tokens_on_password_change"
)
def revoke_oauth_tokens_on_password_change(sender, user, **kwargs):
    """
    A password change or reset ends the user's browser sessions, so it signs the
    OAuth apps out too. Endpoint keys are left alone.
    """

    from jadawel.core.mcp.oauth.tokens import revoke_user_tokens

    revoke_user_tokens(user)
