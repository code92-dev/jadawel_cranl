import time
from dataclasses import dataclass, field
from operator import attrgetter
from typing import TYPE_CHECKING, Optional

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from jadawel.core.cache import local_cache
from jadawel.core.registries import plugin_registry
from jadawel.ws.registries import PageType, PayloadRestriction, page_registry

if TYPE_CHECKING:
    from django.contrib.auth.models import AbstractUser

# A restriction is determined again when an event tells that it changed. This is the
# upper limit in seconds for a change that no event told about.
PAYLOAD_RESTRICTION_MAX_AGE = 30


@dataclass
class PageContext:
    """
    The context about a page and a user when the user
    intends to be subscribed or unsubscribed from
    getting changes relevant to the page.
    """

    web_socket_id: str
    user: Optional["AbstractUser"]
    resolved_page_type: PageType
    page_scope: "PageScope"


@dataclass
class PageScope:
    """
    Represents one page that a user can be subscribed to.
    Different page parameters can be used to represent
    subscriptions to the same page types with different
    values (e.g. being subscribed to a table page with
    table_id=1 or table_id=2)
    """

    page_type: str
    page_parameters: dict[str, any]


@dataclass
class PageSubscription:
    """
    What the connection may receive from the channel group of a subscribed page.
    """

    page_scope: PageScope
    restriction: PayloadRestriction | None
    checked_at: float = field(default_factory=time.monotonic)


def check_page_access(
    user: "AbstractUser", web_socket_id: str, page_scope: PageScope
) -> tuple[bool, PayloadRestriction | None]:
    """
    Checks if the user can be on the page.

    :param user: The user of the connection.
    :param web_socket_id: The web socket id of the connection.
    :param page_scope: The page to check.
    :return: Whether the user can be on the page, and what restricts the payloads
        that the user receives there, if anything.
    """

    page_type = page_registry.get(page_scope.page_type)
    parameters = page_scope.page_parameters

    # The local cache is meant to live as long as a request, but it would live as long
    # as the connection here, and keep answering with the permissions of back then.
    with local_cache.context():
        if not page_type.can_add(user, web_socket_id, **parameters):
            return False, None
        return True, page_type.get_payload_restriction(user, **parameters)


class SubscribedPages:
    """
    Holds information about all pages a user is subscribed to.
    """

    def __init__(self):
        self.pages: list[PageScope] = []

    def add(self, page_scope: PageScope):
        """
        Adds a page to the list of subscribed pages.

        :param page_scope: Page to add.
        """

        if page_scope not in self.pages:
            self.pages.append(page_scope)

    def remove(self, page_scope: PageScope):
        """
        Removes a page from the list of subscribed pages.

        :param page_scope: Page to remove.
        """

        try:
            self.pages.remove(page_scope)
        except ValueError:
            pass

    def is_page_in_permission_group(
        self, page_scope: PageScope, group_name_to_check: str
    ) -> bool:
        """
        Checks whether an instance of PageScope belongs to the provided
        permission group.

        :param page_scope: The page to check.
        :param group_name_to_check: The permission group name that will be
            compared to permission group name of the page.
        :return: True if the page has the same permission group name.
        """

        try:
            page_type = page_registry.get(page_scope.page_type)
        except page_registry.does_not_exist_exception_class:
            return False

        page_perm_group_name = page_type.get_permission_channel_group_name(
            **page_scope.page_parameters
        )
        if page_perm_group_name == group_name_to_check:
            return True
        return False

    def has_pages_with_permission_group(self, group_name_to_check: str) -> bool:
        """
        Utility method that determines whether the list of subscribed
        pages contains any page with the provided permission group.

        This is useful to know for consumers using this class to determine
        if by unsubscribing to a page they should unsubscribe from a
        permission group as well or there are still pages that need the
        same permission group.

        :param group_name_to_check: The permission group name that will be
            compared to permission group names of the subscribed pages.
        :return: True if the list of subscribed pages contains any page matching
            the provided permission group name.
        """

        return any(
            self.is_page_in_permission_group(page, group_name_to_check)
            for page in self.pages
        )

    def copy(self):
        new = SubscribedPages()
        new.pages = self.pages.copy()
        return new

    def __len__(self):
        return len(self.pages)

    def __iter__(self):
        return iter(self.pages)


class CoreConsumer(AsyncJsonWebsocketConsumer):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The subscription per channel group name.
        self.page_subscriptions: dict[str, PageSubscription] = {}
        self.had_payload_restriction = False

    async def connect(self):
        await self.accept()

        user = self.scope["user"]
        web_socket_id = self.scope["web_socket_id"]

        await self.send_json(
            {
                "type": "authentication",
                "success": user is not None,
                "web_socket_id": web_socket_id,
            }
        )

        if not user:
            await self.close()
            return

        self.scope["pages"] = SubscribedPages()
        await self.channel_layer.group_add("users", self.channel_name)

    async def disconnect(self, message):
        await self._remove_all_page_scopes(send_confirmation=False)
        await self.channel_layer.group_discard("users", self.channel_name)

    async def receive_json(self, content, **parameters):
        """
        Processes incoming messages.
        """

        if "page" in content:
            await self._add_page_scope(content)
        if "remove_page" in content:
            await self._remove_page_scope(content)

    async def _get_page_context(
        self, content: dict, page_name_attr: str
    ) -> Optional[PageContext]:
        """
        Helper method that will construct a PageContext object for adding
        or removing page scopes from the consumer.

        :param content: Dictionary representing the JSON that the client sent.
        :param page_name_attr: Identifies the name of the parameter in the
            content dictionary that refers to the page type.
        """

        user = self.scope["user"]
        web_socket_id = self.scope["web_socket_id"]

        if not user:
            return None

        try:
            page_type = page_registry.get(content[page_name_attr])
        except page_registry.does_not_exist_exception_class:
            return None

        parameters = {
            parameter: content.get(parameter) for parameter in page_type.parameters
        }

        return PageContext(
            page_scope=PageScope(
                page_type=content[page_name_attr],
                page_parameters=parameters,
            ),
            resolved_page_type=page_type,
            user=user,
            web_socket_id=web_socket_id,
        )

    async def _add_page_scope(self, content: dict):
        """
        Subscribes the connection to a page abstraction. Based on the provided page
        type we can figure out to which page the connection wants to subscribe to. This
        is for example used when the users visits a page that they might want to
        receive real time updates for.

        :param content: The provided payload by the user. This should contain the page
            type and additional parameters.
        """

        context = await self._get_page_context(content, "page")

        if not context:
            return

        user, web_socket_id, page_type, parameters = attrgetter(
            "user", "web_socket_id", "resolved_page_type", "page_scope.page_parameters"
        )(context)

        page_scope = PageScope(page_type=page_type.type, page_parameters=parameters)
        can_add, restriction = await database_sync_to_async(check_page_access)(
            user, web_socket_id, page_scope
        )

        if not can_add:
            return

        group_name = page_type.get_group_name(**parameters)
        self._set_page_subscription(group_name, page_scope, restriction)
        await self.channel_layer.group_add(group_name, self.channel_name)

        permission_group_name = page_type.get_permission_channel_group_name(
            **parameters
        )
        if permission_group_name:
            await self.channel_layer.group_add(permission_group_name, self.channel_name)

        self.scope["pages"].add(page_scope)

        await self.send_json(
            {"type": "page_add", "page": page_type.type, "parameters": parameters}
        )

    async def _remove_page_scope(self, content: dict, send_confirmation=True):
        """
        Unsubscribes the connection from a page. Based on the provided page
        type and its params we can figure out to which page the connection wants
        to unsubscribe from.

        :param content: The provided payload by the user. This should contain the page
            type and additional parameters.
        :param send_confirmation: If True, the client will receive a confirmation
            message about unsubscribing.
        """

        context = await self._get_page_context(content, "remove_page")

        if not context:
            return

        user, page_type, parameters = attrgetter(
            "user", "resolved_page_type", "page_scope.page_parameters"
        )(context)

        group_name = page_type.get_group_name(**parameters)
        await self.channel_layer.group_discard(group_name, self.channel_name)
        self.page_subscriptions.pop(group_name, None)

        page_scope = PageScope(page_type=page_type.type, page_parameters=parameters)

        self.scope["pages"].remove(page_scope)

        permission_group_name = page_type.get_permission_channel_group_name(
            **parameters
        )
        if permission_group_name and not self.scope[
            "pages"
        ].has_pages_with_permission_group(permission_group_name):
            await self.channel_layer.group_discard(
                permission_group_name, self.channel_name
            )

        if send_confirmation:
            await self.send_json(
                {
                    "type": "page_discard",
                    "page": page_type.type,
                    "parameters": parameters,
                }
            )

    async def _remove_all_page_scopes(self, send_confirmation=True):
        """
        Unsubscribes the connection from all currently subscribed pages.
        """

        if self.scope.get("pages"):
            for page_scope in self.scope["pages"].copy():
                content = {
                    "user": self.scope["user"],
                    "web_socket_id": self.scope["web_socket_id"],
                    "remove_page": page_scope.page_type,
                    **page_scope.page_parameters,
                }
                await self._remove_page_scope(
                    content, send_confirmation=send_confirmation
                )

    async def _remove_page_scopes_associated_with_perm_group(
        self, permission_group_name: str
    ):
        """
        Unsubscribes the connection from all currently subscribed pages associated
        with the provided permission channel group.

        :param permission_group_name: The name of the permission channel group.
        """

        if self.scope.get("pages"):
            for page_scope in self.scope["pages"].copy():
                if self.scope["pages"].is_page_in_permission_group(
                    page_scope, permission_group_name
                ):
                    content = {
                        "user": self.scope["user"],
                        "web_socket_id": self.scope["web_socket_id"],
                        "remove_page": page_scope.page_type,
                        **page_scope.page_parameters,
                    }
                    await self._remove_page_scope(content, send_confirmation=True)

    def _set_page_subscription(
        self,
        group_name: str,
        page_scope: PageScope,
        restriction: PayloadRestriction | None,
    ):
        self.page_subscriptions[group_name] = PageSubscription(page_scope, restriction)
        if restriction is not None:
            self.had_payload_restriction = True

    async def _refresh_page_subscription(self, group_name: str):
        """
        Checks again if, and with what restriction, the user can be on the page.
        Unsubscribes the connection from the page if not.
        """

        page_scope = self.page_subscriptions[group_name].page_scope
        can_add, restriction = await database_sync_to_async(check_page_access)(
            self.scope["user"], self.scope["web_socket_id"], page_scope
        )
        if can_add:
            self._set_page_subscription(group_name, page_scope, restriction)
        else:
            await self._remove_page_scope(
                {"remove_page": page_scope.page_type, **page_scope.page_parameters}
            )

    async def _get_payload_for_user(self, event: dict) -> dict | None:
        """
        Returns what the user of this connection may see of a payload that is
        broadcasted to a channel group, or None if that's nothing.
        """

        payload = event["payload"]
        group_name = event.get("group_name")

        if group_name is None:
            # Sent by a worker that still runs the previous version.
            return None if self.had_payload_restriction else payload

        subscription = self.page_subscriptions.get(group_name)
        if subscription is None:
            # Was still queued when the connection left the page.
            return None

        restriction = subscription.restriction
        if restriction is None:
            return payload

        outdated = [
            name
            for name, other in self.page_subscriptions.items()
            if other.restriction and other.restriction.is_outdated_by(payload)
        ]
        age = time.monotonic() - subscription.checked_at
        if age > PAYLOAD_RESTRICTION_MAX_AGE and group_name not in outdated:
            outdated.append(group_name)
        for name in outdated:
            await self._refresh_page_subscription(name)

        subscription = self.page_subscriptions.get(group_name)
        if subscription is None:
            return None
        if subscription.restriction is None:
            return payload
        return subscription.restriction.restrict(payload, previous=restriction)

    # Event handlers

    async def refresh_page_permissions(self, event):
        """
        Checks all the subscribed pages again if the access of the user of this
        connection has changed.

        :param event: The event containing the ids of the users whose access changed.
        """

        user = self.scope["user"]
        if user is None or user.id not in event["user_ids"]:
            return

        for group_name in list(self.page_subscriptions):
            await self._refresh_page_subscription(group_name)

    async def force_disconnect_users(self, event):
        """
        Closes the connection with this user if their user id is in the provided
        list.

        :param event: The event containing the payload: the user ids that must
            be disconnected and optionally the web socket ids to ignore from
            disconnection.
        """

        disconnect_user_ids = event["user_ids"]
        ignore_web_socket_ids = event["ignore_web_socket_ids"] or []

        user_id = self.scope["user"].id
        web_socket_id = self.scope["web_socket_id"]

        if (
            user_id in disconnect_user_ids
            and web_socket_id not in ignore_web_socket_ids
        ):
            await self.send_json({"type": "force_disconnect"})
            return await self.close()

    async def send_json(self, content, close=False):
        """
        Fork: a plugin may take something out of any message, whatever it is about.
        See PATCHES.md.
        """

        message = await self.encode_json(content)
        for plugin in plugin_registry.registry.values():
            callback = getattr(plugin, "filter_realtime_message", None)
            if callback:
                message = await callback(self.scope.get("user"), message)
        await self.send(text_data=message, close=close)

    async def broadcast_to_users(self, event):
        """
        Broadcasts a message to all the users that are in the provided user_ids list.
        Optionally the ignore_web_socket_id is ignored because that is often the
        sender. Also, if `send_to_all_users` is set to True then all users will be sent
        the payload regardless of `user_ids`, but `ignore_web_socket_id` will still
        be respected.

        :param event: The event containing the payload, user ids and the web socket
            id that must be ignored.
        :type event: dict
        """

        web_socket_id = self.scope["web_socket_id"]
        payload = event["payload"]
        user_ids = event["user_ids"]
        ignore_web_socket_id = event["ignore_web_socket_id"]
        send_to_all_users = event["send_to_all_users"]

        shouldnt_ignore = (
            not ignore_web_socket_id or ignore_web_socket_id != web_socket_id
        )
        if shouldnt_ignore and (self.scope["user"].id in user_ids or send_to_all_users):
            await self.send_json(payload)

    async def broadcast_to_users_individual_payloads(self, event):
        """
        Accepts a payload mapping and sends the payload as JSON if the user_id of the
        consumer is part of the mapping provided

        :param event: The event containing the payload mapping
        """

        web_socket_id = self.scope["web_socket_id"]

        payload_map = event["payload_map"]
        ignore_web_socket_id = event["ignore_web_socket_id"]

        user_id = str(self.scope["user"].id)

        shouldnt_ignore = (
            not ignore_web_socket_id or ignore_web_socket_id != web_socket_id
        )

        if shouldnt_ignore and user_id in payload_map:
            await self.send_json(payload_map[user_id])

    async def broadcast_to_group(self, event):
        """
        Broadcasts a message to all the users that are in the provided group name.

        :param event: The event containing the payload, group name and the web socket
            id that must be ignored.
        :type event: dict
        """

        web_socket_id = self.scope["web_socket_id"]
        ignore_web_socket_id = event["ignore_web_socket_id"]
        exclude_user_ids = set(event.get("exclude_user_ids", None) or [])
        user_id = self.scope["user"].id

        if user_id in exclude_user_ids:
            return

        if not ignore_web_socket_id or ignore_web_socket_id != web_socket_id:
            payload = await self._get_payload_for_user(event)
            if payload is not None:
                await self.send_json(payload)

    async def users_removed_from_permission_group(self, event):
        """
        Event handler that reacts to a situation when one or many users were
        revoked access to resources associated with a permission channel group.

        When that happens the consumer has to check whether it is the consumer of
        the involved user and if so, remove itself from all pages associated with
        the permission channel group.
        """

        user_ids_to_remove = event["user_ids_to_remove"]
        user_id = self.scope["user"].id

        if user_id in user_ids_to_remove:
            await self._remove_page_scopes_associated_with_perm_group(
                event["permission_group_name"]
            )
