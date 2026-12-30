import json
from typing import Any, Dict, List, Optional, Tuple, TypedDict

from django.contrib.auth.models import AbstractUser
from django.core.exceptions import FieldDoesNotExist
from django.db.models import ForeignKey

from jadawel.contrib.builder.elements.handler import ElementHandler
from jadawel.contrib.builder.elements.mixins import (
    CollectionElementTypeMixin,
    ContainerElementTypeMixin,
)
from jadawel.contrib.builder.elements.models import Element
from jadawel.contrib.builder.elements.service import ElementService
from jadawel.contrib.builder.elements.signals import elements_moved
from jadawel.contrib.builder.pages.handler import PageHandler
from jadawel.contrib.builder.pages.models import Page
from jadawel.contrib.builder.workflow_actions.models import BuilderWorkflowAction
from jadawel.core.action.exceptions import ValuesChangedSinceAction
from jadawel.core.encoders import JSONEncoderSupportingDataClasses
from jadawel.core.user_files.models import UserFile

# The place of an element is changed by moving it.
PLACE_FIELDS = ("parent_element_id", "place_in_container")

DATA_SOURCE_LINK_FIELDS = ("data_source_id", "schema_property", "property_options")


class ElementPosition(TypedDict):
    page_id: int
    parent_element_id: Optional[int]
    place_in_container: Optional[str]
    # The elements that follow, nearest first. The nearest one can be gone by the time
    # the element moves back.
    next_element_ids: List[int]


class ElementUndoHandler:
    """
    Reads the state of an element before and after a change, and puts it back.
    """

    def export_values(self, element: Element) -> Dict[str, Any]:
        """
        Returns everything the property panel can change about the element, in a form
        that can be stored in an action and given to `prepare_values`.
        """

        element_type = element.get_type()
        values = {}
        for name in ElementHandler.allowed_fields_update + element_type.allowed_fields:
            if name in PLACE_FIELDS:
                continue
            try:
                field = element._meta.get_field(name)
            except FieldDoesNotExist:
                continue
            key = field.attname if isinstance(field, ForeignKey) else name
            values[key] = getattr(element, key)

        values.update(element_type.export_undo_values(element))
        return json.loads(json.dumps(values, cls=JSONEncoderSupportingDataClasses))

    def get_changed_values(
        self, before: Dict[str, Any], after: Dict[str, Any]
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """
        Keeps the values that differ, so that undoing a change leaves the changes of
        others to the same element alone.
        """

        changed = [key for key in after if before.get(key) != after[key]]
        return {key: before[key] for key in changed}, {
            key: after[key] for key in changed
        }

    def check_lists_unchanged(self, element: Element, expected: Dict[str, Any]):
        """
        Lists like the columns of a table are put back as a whole. So that can't be done
        if somebody else changed them after the action, which would undo their work too.

        :param element: The element as it is now.
        :param expected: The values the action left behind.
        :raises ValuesChangedSinceAction: If a list is different now.
        """

        names = [
            name
            for name in element.get_type().export_undo_values(element)
            if name in expected
        ]
        if not names:
            return

        current = self.export_values(element)
        # Links that went away together with their page are not a change.
        builder = element.page.builder
        expected, current = [
            PageHandler().without_links_to_missing_pages(
                builder, {name: values[name] for name in names}
            )
            for values in (expected, current)
        ]
        if "pages" in expected:
            page_ids = set(builder.page_set.values_list("id", flat=True))
            expected["pages"] = [id for id in expected["pages"] if id in page_ids]
        if expected != current:
            raise ValuesChangedSinceAction()

    def prepare_values(self, element: Element, values: Dict[str, Any]) -> Dict:
        """
        Turns exported values back into what `ElementService.update_element` expects.
        """

        values = PageHandler().without_links_to_missing_pages(
            element.page.builder, values
        )
        prepared = {}
        for key, value in values.items():
            try:
                field = element._meta.get_field(key)
            except FieldDoesNotExist:
                prepared[key] = value
                continue
            if isinstance(field, ForeignKey) and field.related_model is UserFile:
                prepared[field.name] = UserFile.objects.filter(id=value).first()
            else:
                prepared[key] = value
        return element.get_type().prepare_undo_values(element, prepared)

    def get_workflow_action_ids(self, element: Element) -> List[int]:
        return list(
            BuilderWorkflowAction.objects.filter(element_id=element.id).values_list(
                "id", flat=True
            )
        )

    def get_children_places(self, element: Element) -> Dict[str, List[str]]:
        """
        Returns the place and the order of the children of a container. Removing a
        column moves the children it had to another one.
        """

        if not isinstance(element.get_type(), ContainerElementTypeMixin):
            return {}

        return {
            str(child_id): [place, str(order)]
            for child_id, place, order in Element.objects.filter(
                parent_element_id=element.id
            ).values_list("id", "place_in_container", "order")
        }

    def restore_children_places(self, element: Element, places: Dict[str, List[str]]):
        children = list(
            Element.objects.filter(
                parent_element_id=element.id, id__in=[int(id) for id in places]
            )
        )
        if not children:
            return

        for child in children:
            child.place_in_container, child.order = places[str(child.id)]
        Element.objects.bulk_update(children, ["place_in_container", "order"])

        page = element.page
        ElementHandler().clear_page_elements_cache(page)
        elements_moved.send(
            self,
            page=page,
            elements=list(
                ElementHandler().get_elements(
                    page,
                    base_queryset=Element.objects.filter(
                        id__in=[child.id for child in children]
                    ),
                )
            ),
        )

    def get_position(self, element: Element) -> ElementPosition:
        siblings = list(
            Element.objects.filter(
                page_id=element.page_id,
                parent_element_id=element.parent_element_id,
                place_in_container=element.place_in_container,
            )
            .order_by("order", "id")
            .values_list("id", flat=True)
        )
        return {
            "page_id": element.page_id,
            "parent_element_id": element.parent_element_id,
            "place_in_container": element.place_in_container,
            "next_element_ids": siblings[siblings.index(element.id) + 1 :],
        }

    def move_to_position(
        self, user: AbstractUser, element: Element, position: ElementPosition
    ) -> Element:
        handler = ElementHandler()
        parent_element = (
            handler.get_element(position["parent_element_id"])
            if position["parent_element_id"]
            else None
        )
        candidates = Element.objects.filter(
            id__in=position["next_element_ids"],
            page_id=position["page_id"],
            parent_element_id=position["parent_element_id"],
            place_in_container=position["place_in_container"],
        ).in_bulk()
        before = next(
            (
                candidates[element_id]
                for element_id in position["next_element_ids"]
                if element_id in candidates
            ),
            None,
        )
        return ElementService().move_element(
            user,
            PageHandler().get_page(position["page_id"]),
            element,
            parent_element,
            position["place_in_container"],
            before=before,
        )

    def get_data_source_links(
        self, element: Element, target_page: Page
    ) -> Dict[str, Dict[str, Any]]:
        """
        Returns the links to data sources that moving the element (and everything inside
        it) to the shared page can drop.
        """

        if not target_page.shared or element.page.shared:
            return {}

        element_ids = [element.id, *ElementHandler().get_descendant_ids(element)]
        elements = ElementHandler().get_elements(
            element.page, base_queryset=Element.objects.filter(id__in=element_ids)
        )
        links = {}
        for candidate in elements:
            if (
                isinstance(candidate.get_type(), CollectionElementTypeMixin)
                and candidate.data_source_id
            ):
                values = self.export_values(candidate)
                links[str(candidate.id)] = {
                    name: values[name] for name in DATA_SOURCE_LINK_FIELDS
                }
        return links

    def restore_data_source_links(
        self, user: AbstractUser, links: Dict[str, Dict[str, Any]]
    ):
        for element_id, values in links.items():
            element = (
                Element.objects.filter(id=int(element_id))
                .select_related("page__builder__workspace")
                .first()
            )
            if element is None:
                continue
            element = element.specific
            if element.data_source_id is None:
                ElementService().update_element(
                    user, element, **self.prepare_values(element, values)
                )
