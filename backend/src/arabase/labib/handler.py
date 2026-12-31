"""Signing in with a Labib account, and connecting Labib without a question.

Labib and Jadawel belong to the same company. Someone who presses "Connect" in Labib
already said yes there, so Jadawel doesn't ask again: it finds or makes their account,
gives Labib a workspace of its own, and lets it build there. What keeps that safe:

- the pass is signed by Labib's server, works once and for minutes, and names the one
  sign-in request it may answer (`passes`);
- an account of a staff member, or one with two-factor authentication, is never opened
  by a pass alone;
- a pass never links or connects the account someone happens to be signed in to, or a
  link sent by a stranger could open it for them;
- Labib's agents reach only the workspace made for them, and can't delete.
"""

from dataclasses import dataclass
from urllib.parse import urlparse

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AbstractUser, AnonymousUser
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import QueryDict

from arabase.labib.exceptions import (
    LabibAccountUnavailable,
    LabibNeedsConsent,
    LabibPassInvalid,
)
from arabase.labib.models import LabibAccount, LabibConnection
from arabase.labib.passes import LabibPass
from arabase.mcp.connections.actions import ConnectMCPClientActionType
from arabase.mcp.connections.handler import (
    MCPConnectionChanged,
    MCPToolsNotAvailable,
)
from arabase.mcp.protection.policy_commands import MCPProtectionPolicyNotReady
from arabase.mcp.tool_catalog import (
    GROUP_DATABASE_EDIT,
    GROUP_DATABASE_READ,
    GROUP_PAGE_EDIT,
    GROUP_PAGE_READ,
    GROUP_UNDO,
)
from jadawel.contrib.database.application_types import DatabaseApplicationType
from jadawel.core.action.registries import action_type_registry
from jadawel.core.actions import CreateWorkspaceActionType
from jadawel.core.auth_provider.handler import PasswordProviderHandler
from jadawel.core.exceptions import PermissionException
from jadawel.core.handler import CoreHandler
from jadawel.core.mcp.models import MCPEndpoint
from jadawel.core.mcp.oauth.authorize import (
    issue_code,
    requested_legacy_key,
    validate_query,
)
from jadawel.core.mcp.oauth.validators import LOOPBACK_HOSTS
from jadawel.core.mcp.registries import mcp_tool_registry
from jadawel.core.models import (
    WORKSPACE_USER_PERMISSION_ADMIN,
    Application,
    Workspace,
    WorkspaceUser,
)
from jadawel.core.registries import plugin_registry
from jadawel.core.two_factor_auth.handler import TwoFactorAuthHandler
from jadawel.core.user.exceptions import (
    DeactivatedUserException,
    UserAlreadyExist,
)
from jadawel.core.user.handler import UserHandler

User = get_user_model()

# Everything it takes to build an app. Deleting stays with the person.
BUILD_GROUPS = (
    GROUP_DATABASE_READ,
    GROUP_DATABASE_EDIT,
    GROUP_PAGE_READ,
    GROUP_PAGE_EDIT,
    GROUP_UNDO,
)
CLIENT_NAME = {"ar": "لبيب", "en": "Labib"}
DATABASE_NAME = {"ar": "تطبيقاتي", "en": "My apps"}


@dataclass(frozen=True, slots=True)
class Found:
    """What a pass leads to. Without a user, the person has something to do first."""

    user: AbstractUser | None = None
    # "sign_in": into their Jadawel account, once. "switch": to their own account, as
    # the browser is signed in to another one.
    ask: str | None = None
    email: str = ""


def _may_be_opened_by_a_pass(user: AbstractUser) -> bool:
    return not user.is_staff and TwoFactorAuthHandler().get_provider(user) is None


def _check_usable(user: AbstractUser) -> None:
    if not user.is_active or user.profile.to_be_deleted:
        raise LabibAccountUnavailable()


class LabibAccountHandler:
    def find(
        self, labib: LabibPass, current: AbstractUser | None, switch: bool
    ) -> Found:
        """
        The account to go on with, or what the person has to do first. Nothing is
        changed. A user of None with nothing to ask means there is no account yet.

        :param current: Who the browser is signed in as.
        :param switch: Whether the person agreed to leave that account.
        :raises LabibAccountUnavailable: When their account can't be used.
        """

        linked = LabibAccount.objects.filter(labib_id=labib.labib_id).first()
        # The link counts for more than the address: either may change it later.
        account = linked.user if linked else self._by_email(labib.email)
        if account is not None:
            _check_usable(account)

        if current is not None and current != account and not switch:
            return Found(ask="switch", email=account.email if account else labib.email)

        if account is None or account == current:
            return Found(user=account)
        # An address nobody confirmed here may have been typed in by someone else.
        proved = linked is not None or account.profile.email_verified
        if proved and _may_be_opened_by_a_pass(account):
            return Found(user=account)
        return Found(ask="sign_in", email=account.email)

    def _by_email(self, email: str) -> AbstractUser | None:
        return (
            User.objects.select_related("profile")
            .filter(Q(email=email) | Q(username=email))
            .first()
        )

    def link(self, labib: LabibPass, user: AbstractUser) -> None:
        LabibAccount.objects.update_or_create(
            user=user, defaults={"labib_id": labib.labib_id}
        )

    def create(self, labib: LabibPass) -> AbstractUser:
        """
        An account without a password: the person signs in with Labib, or sets one
        with "forgot password". Labib confirmed the address, so no email is sent.

        :raises LabibAccountUnavailable: When this server takes no new accounts.
        """

        if not CoreHandler().get_settings().allow_new_signups:
            raise LabibAccountUnavailable()
        try:
            user = UserHandler().force_create_user(
                email=labib.email,
                name=labib.name,
                password=None,
                language=labib.language,
            )
        except (UserAlreadyExist, DeactivatedUserException) as exc:
            raise LabibAccountUnavailable() from exc
        user.set_unusable_password()
        user.save(update_fields=["password"])
        profile = user.profile
        profile.email_verified = True
        # The first workspace is made for them, which is what onboarding is for.
        profile.completed_onboarding = True
        profile.save(update_fields=["email_verified", "completed_onboarding"])
        for plugin in plugin_registry.registry.values():
            plugin.user_created(user, None, None, None)
        PasswordProviderHandler.get().user_signed_in(user)
        return user


class LabibConnectionHandler:
    def check_request(self, request, labib: LabibPass, query: str):
        """
        Validates the sign-in request of the app the pass was made for.

        :raises OAuthToolkitError: When the request itself is wrong.
        :raises LabibPassInvalid: When it isn't the request the pass names, or it
            doesn't come back to Labib.
        """

        # Checked before the library sees it, which may fetch or store something.
        challenges = QueryDict(query).getlist("code_challenge")
        if labib.challenge is None or challenges != [labib.challenge]:
            raise LabibPassInvalid()
        authorize_request, credentials = validate_query(request, AnonymousUser(), query)
        redirect = urlparse(credentials["redirect_uri"])
        origin = f"{redirect.scheme}://{redirect.netloc}"
        if requested_legacy_key(authorize_request) is not None or (
            redirect.hostname not in LOOPBACK_HOSTS and origin != settings.LABIB_URL
        ):
            raise LabibPassInvalid()
        return authorize_request, credentials

    def connect(
        self, user: AbstractUser, labib: LabibPass, authorize_request, credentials
    ) -> str:
        """
        Connects Labib to its workspace and returns where the browser goes next.

        :raises LabibNeedsConsent: When only the person can decide it.
        """

        client_id = credentials["client_id"]
        try:
            workspace = self.workspace(user, labib.language)
            before = MCPEndpoint.objects.filter(
                user=user, workspace=workspace, oauth_client_id=client_id
            ).first()
            endpoint = action_type_registry.get(ConnectMCPClientActionType.type).do(
                user,
                workspace,
                client_id,
                CLIENT_NAME[labib.language],
                self._tools(before),
                None if before else [],
                True,
                False,
            )
        except (
            MCPConnectionChanged,
            MCPToolsNotAvailable,
            MCPProtectionPolicyNotReady,
            PermissionException,
        ) as exc:
            raise LabibNeedsConsent() from exc
        LabibConnection.objects.get_or_create(endpoint=endpoint)
        authorize_request.user = user
        return issue_code(authorize_request, credentials, endpoint)

    def _tools(self, before: MCPEndpoint | None) -> list[str]:
        """What it takes to build, and whatever the person had chosen on top."""

        kept = set(before.allowed_tools or []) if before else set()
        return [
            tool.type
            for tool in mcp_tool_registry.get_enabled_tools()
            if tool.group in BUILD_GROUPS or tool.type in kept
        ]

    def workspace(self, user: AbstractUser, language: str) -> Workspace:
        """
        Labib's own workspace, where every app it makes is kept: the one it already
        has, else one only this person is in that is named after it, else a new one.
        Never another one of theirs, not even one they picked for Labib by hand
        before, so nobody has to be asked what the agents may see.
        """

        mine = Workspace.objects.filter(workspaceuser__user=user)
        endpoint = (
            MCPEndpoint.objects.filter(
                user=user, workspace__in=mine, labib_connection__isnull=False
            )
            .order_by("-labib_connection__created_on", "-id")
            .first()
        )
        workspace = endpoint.workspace if endpoint else self._named(user)
        if workspace is None:
            workspace = CreateWorkspaceActionType.do(
                user, CLIENT_NAME[language]
            ).workspace
        if not Application.objects.filter(workspace=workspace, trashed=False).exists():
            CoreHandler().create_application(
                user,
                workspace,
                DatabaseApplicationType.type,
                name=DATABASE_NAME[language],
            )
        return workspace

    def _named(self, user: AbstractUser) -> Workspace | None:
        names = {name.casefold() for name in CLIENT_NAME.values()}
        for workspace_user in (
            WorkspaceUser.objects.filter(
                user=user, permissions=WORKSPACE_USER_PERMISSION_ADMIN
            )
            .select_related("workspace")
            .order_by("order", "id")
        ):
            workspace = workspace_user.workspace
            if (
                workspace.name.strip().casefold() in names
                and workspace.workspaceuser_set.count() == 1
            ):
                return workspace
        return None


def enter(request, labib: LabibPass, current, switch: bool, query: str | None):
    """
    Signs the person in and, with a query, connects the app that sent it.

    :return: What `LabibAccountHandler.find` found, and where to go next, if
        anywhere. When something has to be asked, the pass stays good.
    """

    checked = (
        LabibConnectionHandler().check_request(request, labib, query) if query else None
    )
    accounts = LabibAccountHandler()
    found = accounts.find(labib, current, switch)
    if found.ask:
        return found, None
    labib.use()
    try:
        with transaction.atomic():
            user = found.user or accounts.create(labib)
            accounts.link(labib, user)
            redirect_url = None
            if checked:
                redirect_url = LabibConnectionHandler().connect(user, labib, *checked)
            elif found.user is None:
                # Someone new finds the workspace their apps will be in, not nothing.
                LabibConnectionHandler().workspace(user, labib.language)
    except IntegrityError as exc:
        # The same person at the same moment on two devices.
        labib.give_back()
        raise LabibAccountUnavailable() from exc
    except Exception:
        labib.give_back()
        raise
    return Found(user=user), redirect_url
