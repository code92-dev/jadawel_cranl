import pytest

from jadawel.contrib.builder.elements.collection_field_types import (
    LinkCollectionFieldType,
)
from jadawel.contrib.builder.pages.trash_types import PageTrashableItemType
from jadawel.core.formula.field import JADAWEL_FORMULA_VERSION_INITIAL
from jadawel.core.formula.types import JADAWEL_FORMULA_MODE_SIMPLE
from jadawel.core.trash.signals import permanently_deleted


@pytest.mark.django_db
def test_page_deletion_updates_link_collection_navigate_to_page_id(data_fixture):
    user = data_fixture.create_user()
    builder = data_fixture.create_builder_application(user=user)
    page = data_fixture.create_builder_page(builder=builder)
    destination_page = data_fixture.create_builder_page(builder=builder)
    table_element = data_fixture.create_builder_table_element(
        page=page,
        fields=[
            {
                "name": "Link",
                "type": "link",
                "config": {
                    "page_parameters": [],
                    "navigate_to_page_id": destination_page.id,
                    "navigation_type": "page",
                    "navigate_to_url": "",
                    "link_name": "'Click me'",
                    "target": "self",
                },
            },
        ],
    )
    field = table_element.fields.get(type=LinkCollectionFieldType.type)
    permanently_deleted.send(
        PageTrashableItemType.type,
        trash_item_id=destination_page.id,
        trash_item=destination_page,
        parent_id=None,
    )
    field.refresh_from_db()
    assert field.config == {
        "target": "self",
        "link_name": {
            "formula": "'Click me'",
            "mode": JADAWEL_FORMULA_MODE_SIMPLE,
            "version": JADAWEL_FORMULA_VERSION_INITIAL,
        },
        "navigate_to_url": {
            "formula": "",
            "mode": JADAWEL_FORMULA_MODE_SIMPLE,
            "version": JADAWEL_FORMULA_VERSION_INITIAL,
        },
        "navigation_type": "page",
        "page_parameters": [],
        "navigate_to_page_id": None,
    }
