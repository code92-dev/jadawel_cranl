from django.db import IntegrityError, transaction

import pytest


@pytest.mark.once_per_day_in_ci
def test_0010_remove_orphan_collection_fields_forwards(
    migrator, teardown_table_metadata
):
    migrate_from = [
        ("builder", "0009_element_visibility"),
    ]
    migrate_to = [
        ("builder", "0010_remove_orphan_collection_fields"),
    ]

    old_state = migrator.migrate(migrate_from)

    ContentType = old_state.apps.get_model("contenttypes", "ContentType")
    Workspace = old_state.apps.get_model("core", "Workspace")
    Builder = old_state.apps.get_model("builder", "Builder")
    Page = old_state.apps.get_model("builder", "Page")
    TableElement = old_state.apps.get_model("builder", "TableElement")
    CollectionField = old_state.apps.get_model("builder", "CollectionField")

    workspace = Workspace.objects.create(name="Workspace")
    builder = Builder.objects.create(
        order=2,
        name="Builder",
        workspace=workspace,
        content_type=ContentType.objects.get_for_model(Builder),
    )
    page = Page.objects.create(order=2, builder=builder, name="Page", path="page/")
    collection_field1 = CollectionField.objects.create(
        order=1, name="test1", type="text", config={}
    )
    # This orphan collection field should be deleted
    CollectionField.objects.create(order=1, name="test2", type="text", config={})
    table_element = TableElement.objects.create(
        order=1,
        page=page,
        items_per_page=5,
        content_type=ContentType.objects.get_for_model(TableElement),
    )
    table_element.fields.add(collection_field1)

    new_state = migrator.migrate(migrate_to)

    CollectionField = new_state.apps.get_model("builder", "CollectionField")

    assert CollectionField.objects.count() == 1
    assert CollectionField.objects.first().name == "test1"


@pytest.mark.once_per_day_in_ci
# You must add --run-once-per-day-in-ci to execute this test
def test_0018_resolve_collection_field_configs(migrator, teardown_table_metadata):
    migrate_from = [
        ("builder", "0017_repeatelement"),
    ]
    migrate_to = [
        ("builder", "0018_resolve_collection_field_configs"),
    ]

    old_state = migrator.migrate(migrate_from)

    ContentType = old_state.apps.get_model("contenttypes", "ContentType")
    Workspace = old_state.apps.get_model("core", "Workspace")
    Builder = old_state.apps.get_model("builder", "Builder")
    Page = old_state.apps.get_model("builder", "Page")
    TableElement = old_state.apps.get_model("builder", "TableElement")
    CollectionField = old_state.apps.get_model("builder", "CollectionField")

    workspace = Workspace.objects.create(name="Workspace")
    builder = Builder.objects.create(
        order=2,
        name="Builder",
        workspace=workspace,
        content_type=ContentType.objects.get_for_model(Builder),
    )
    page = Page.objects.create(order=2, builder=builder, name="Page", path="page/")

    field_without_target = CollectionField.objects.create(
        order=1,
        name="test1",
        type="link",
        config={
            "link_name": "My link",
            "navigate_to_page_id": 2,
            "navigate_to_url": "",
            "navigation_type": "page",
            "page_parameters": [],
        },
    )

    field_without_page_parameters = CollectionField.objects.create(
        order=2,
        name="test2",
        type="link",
        config={
            "link_name": "badger",
            "navigate_to_page_id": 2,
            "navigate_to_url": "",
            "navigation_type": "page",
            "target": "self",
        },
    )

    table_element = TableElement.objects.create(
        order=1,
        page=page,
        items_per_page=5,
        content_type=ContentType.objects.get_for_model(TableElement),
    )
    table_element.fields.add(field_without_target)
    table_element.fields.add(field_without_page_parameters)

    migrator.migrate(migrate_to)

    field_without_target.refresh_from_db()
    assert field_without_target.config["target"] == "self"

    field_without_page_parameters.refresh_from_db()
    assert field_without_page_parameters.config["page_parameters"] == []


@pytest.mark.once_per_day_in_ci
# You must add --run-once-per-day-in-ci to execute this test
def test_0025_theme_config_block(migrator, teardown_table_metadata):
    migrate_from = [
        ("builder", "0024_element_role_type_element_roles"),
    ]
    migrate_to = [
        ("builder", "0025_buttonthemeconfigblock_colorthemeconfigblock_and_more"),
    ]

    old_state = migrator.migrate(migrate_from)

    ContentType = old_state.apps.get_model("contenttypes", "ContentType")
    Workspace = old_state.apps.get_model("core", "Workspace")
    Builder = old_state.apps.get_model("builder", "Builder")

    workspace = Workspace.objects.create(name="Workspace")
    builder = Builder.objects.create(
        order=2,
        name="Builder",
        workspace=workspace,
        content_type=ContentType.objects.get_for_model(Builder),
    )

    builder.mainthemeconfigblock.primary_color = "#f00000ff"
    builder.mainthemeconfigblock.secondary_color = "#0eaa42ff"
    builder.mainthemeconfigblock.heading_1_font_size = "#0eaa42ff"
    builder.mainthemeconfigblock.heading_1_font_size = 30
    builder.mainthemeconfigblock.heading_1_color = "#ff0000ff"
    builder.mainthemeconfigblock.heading_2_font_size = 20
    builder.mainthemeconfigblock.heading_2_color = "#070810ff"
    builder.mainthemeconfigblock.heading_3_font_size = 16
    builder.mainthemeconfigblock.heading_3_color = "#070810ff"

    builder.mainthemeconfigblock.save()

    new_state = migrator.migrate(migrate_to)

    Builder = new_state.apps.get_model("builder", "Builder")
    builder = Builder.objects.get(id=builder.id)

    assert builder.colorthemeconfigblock.primary_color == "#f00000ff"
    assert builder.colorthemeconfigblock.secondary_color == "#0eaa42ff"
    assert builder.typographythemeconfigblock.heading_1_font_size == 30
    assert builder.typographythemeconfigblock.heading_1_text_color == "#ff0000ff"
    assert builder.typographythemeconfigblock.heading_2_font_size == 20
    assert builder.typographythemeconfigblock.heading_2_text_color == "#070810ff"
    assert builder.typographythemeconfigblock.heading_3_font_size == 16
    assert builder.typographythemeconfigblock.heading_3_text_color == "#070810ff"
    assert builder.buttonthemeconfigblock.button_background_color == "primary"


@pytest.mark.once_per_day_in_ci
# You must add --run-once-per-day-in-ci to execute this test
def test_0025_element_properties(migrator, teardown_table_metadata):
    migrate_from = [
        ("builder", "0024_element_role_type_element_roles"),
    ]
    migrate_to = [
        ("builder", "0025_buttonthemeconfigblock_colorthemeconfigblock_and_more"),
    ]

    old_state = migrator.migrate(migrate_from)

    ContentType = old_state.apps.get_model("contenttypes", "ContentType")
    Workspace = old_state.apps.get_model("core", "Workspace")
    Builder = old_state.apps.get_model("builder", "Builder")
    Page = old_state.apps.get_model("builder", "Page")

    TableElement = old_state.apps.get_model("builder", "TableElement")
    HeadingElement = old_state.apps.get_model("builder", "HeadingElement")
    ButtonElement = old_state.apps.get_model("builder", "ButtonElement")
    LinkElement = old_state.apps.get_model("builder", "LinkElement")
    FormContainerElement = old_state.apps.get_model("builder", "FormContainerElement")

    workspace = Workspace.objects.create(name="Workspace")
    builder = Builder.objects.create(
        order=2,
        name="Builder",
        workspace=workspace,
        content_type=ContentType.objects.get_for_model(Builder),
    )
    builder.mainthemeconfigblock.secondary_color = "#0eaa42ff"
    builder.mainthemeconfigblock.border_color = "#0eaa42ff"
    builder.mainthemeconfigblock.save()

    page = Page.objects.create(order=2, builder=builder, name="Page", path="page/")

    TableElement.objects.create(
        order=1,
        page=page,
        items_per_page=5,
        content_type=ContentType.objects.get_for_model(TableElement),
        button_color="#CCCCCCCC",
    )
    ButtonElement.objects.create(
        order=2,
        page=page,
        button_color="#CC00CCCC",
        content_type=ContentType.objects.get_for_model(ButtonElement),
    )
    ButtonElement.objects.create(
        order=3,
        page=page,
        button_color="secondary",
        content_type=ContentType.objects.get_for_model(ButtonElement),
    )
    ButtonElement.objects.create(
        order=4,
        page=page,
        button_color="border",
        content_type=ContentType.objects.get_for_model(ButtonElement),
    )
    ButtonElement.objects.create(
        order=5,
        page=page,
        button_color="blue",
        content_type=ContentType.objects.get_for_model(ButtonElement),
    )
    LinkElement.objects.create(
        order=2,
        page=page,
        button_color="#CCCC00CC",
        content_type=ContentType.objects.get_for_model(LinkElement),
    )
    FormContainerElement.objects.create(
        order=2,
        page=page,
        button_color="#CCCCCC00",
        content_type=ContentType.objects.get_for_model(FormContainerElement),
    )
    HeadingElement.objects.create(
        order=2,
        page=page,
        font_color="#0000CCCC",
        content_type=ContentType.objects.get_for_model(HeadingElement),
    )
    HeadingElement.objects.create(
        order=3,
        page=page,
        font_color="default",
        content_type=ContentType.objects.get_for_model(HeadingElement),
    )

    new_state = migrator.migrate(migrate_to)

    ButtonElement = new_state.apps.get_model("builder", "ButtonElement")
    HeadingElement = new_state.apps.get_model("builder", "HeadingElement")
    LinkElement = new_state.apps.get_model("builder", "LinkElement")
    FormContainerElement = new_state.apps.get_model("builder", "FormContainerElement")
    TableElement = new_state.apps.get_model("builder", "TableElement")

    [heading1, heading2] = HeadingElement.objects.filter(page__builder_id=builder.id)
    [button1, button2, button3, button4] = ButtonElement.objects.filter(
        page__builder_id=builder.id
    )
    link = LinkElement.objects.get(page__builder_id=builder.id)
    form = FormContainerElement.objects.get(page__builder_id=builder.id)
    table = TableElement.objects.get(page__builder_id=builder.id)

    assert table.styles == {
        "button": {
            "button_background_color": "#CCCCCCCC",
            "button_hover_background_color": "#dbdbdbcc",
        }
    }
    assert button1.styles == {
        "button": {
            "button_background_color": "#CC00CCCC",
            "button_hover_background_color": "#db4cdbcc",
        }
    }
    assert button2.styles == {
        "button": {
            "button_background_color": "secondary",
            "button_hover_background_color": "#56c37aff",
        }
    }
    assert button3.styles == {
        "button": {
            "button_background_color": "border",
            "button_hover_background_color": "#56c37aff",
        }
    }
    assert button4.styles == {
        "button": {
            "button_background_color": "blue",
            "button_hover_background_color": "blue",
        }
    }
    assert link.styles == {
        "button": {
            "button_background_color": "#CCCC00CC",
            "button_hover_background_color": "#dbdb4ccc",
        }
    }
    assert form.styles == {
        "button": {
            "button_background_color": "#CCCCCC00",
            "button_hover_background_color": "#dbdbdb00",
        }
    }
    assert heading1.styles == {
        "typography": {
            "heading_1_text_color": "#0000CCCC",
        }
    }
    assert heading2.styles == {}


@pytest.mark.once_per_day_in_ci
# You must add --run-once-per-day-in-ci to execute this test
def test_0026_element_styles(migrator, teardown_table_metadata):
    migrate_from = [
        ("builder", "0024_element_role_type_element_roles"),
    ]
    migrate_to = [
        ("builder", "0026_add_more_style_properties"),
    ]

    old_state = migrator.migrate(migrate_from)

    ContentType = old_state.apps.get_model("contenttypes", "ContentType")
    Workspace = old_state.apps.get_model("core", "Workspace")
    Builder = old_state.apps.get_model("builder", "Builder")
    Page = old_state.apps.get_model("builder", "Page")

    ButtonElement = old_state.apps.get_model("builder", "ButtonElement")
    HeadingElement = old_state.apps.get_model("builder", "HeadingElement")
    LinkElement = old_state.apps.get_model("builder", "LinkElement")
    TextElement = old_state.apps.get_model("builder", "TextElement")
    ImageElement = old_state.apps.get_model("builder", "ImageElement")
    TableElement = old_state.apps.get_model("builder", "TableElement")
    FormContainerElement = old_state.apps.get_model("builder", "FormContainerElement")

    workspace = Workspace.objects.create(name="Workspace")
    builder = Builder.objects.create(
        order=2,
        name="Builder",
        workspace=workspace,
        content_type=ContentType.objects.get_for_model(Builder),
    )
    page = Page.objects.create(order=2, builder=builder, name="Page", path="page/")
    builder.mainthemeconfigblock.secondary_color = "#0eaa42ff"
    builder.mainthemeconfigblock.border_color = "#0eaa42ff"
    builder.mainthemeconfigblock.save()

    HeadingElement.objects.create(
        order=2,
        page=page,
        alignment="center",
        content_type=ContentType.objects.get_for_model(HeadingElement),
    )
    ButtonElement.objects.create(
        order=2,
        page=page,
        alignment="right",
        content_type=ContentType.objects.get_for_model(ButtonElement),
    )
    ButtonElement.objects.create(
        order=3,
        page=page,
        button_color="#CCCCCCCC",
        alignment="right",
        content_type=ContentType.objects.get_for_model(ButtonElement),
    )
    ButtonElement.objects.create(
        order=4,
        page=page,
        button_color="secondary",
        content_type=ContentType.objects.get_for_model(ButtonElement),
    )
    ButtonElement.objects.create(
        order=5,
        page=page,
        button_color="blue",
        content_type=ContentType.objects.get_for_model(ButtonElement),
    )
    LinkElement.objects.create(
        order=2,
        page=page,
        button_color="#CCCC00CC",
        alignment="right",
        variant="button",
        content_type=ContentType.objects.get_for_model(LinkElement),
    )
    LinkElement.objects.create(
        order=3,
        page=page,
        button_color="#CCCC00CC",
        alignment="right",
        variant="link",
        content_type=ContentType.objects.get_for_model(LinkElement),
    )
    LinkElement.objects.create(
        order=4,
        page=page,
        button_color="border",
        content_type=ContentType.objects.get_for_model(LinkElement),
    )
    TextElement.objects.create(
        order=2,
        page=page,
        alignment="right",
        content_type=ContentType.objects.get_for_model(TextElement),
    )
    ImageElement.objects.create(
        order=2,
        page=page,
        style_image_constraint="full-width",
        alignment="center",
        style_max_width="50",
        style_max_height="50",
        content_type=ContentType.objects.get_for_model(ImageElement),
    )
    FormContainerElement.objects.create(
        order=2,
        page=page,
        content_type=ContentType.objects.get_for_model(FormContainerElement),
    )
    TableElement.objects.create(
        order=1,
        page=page,
        items_per_page=5,
        content_type=ContentType.objects.get_for_model(TableElement),
    )

    new_state = migrator.migrate(migrate_to)

    ButtonElement = new_state.apps.get_model("builder", "ButtonElement")
    HeadingElement = new_state.apps.get_model("builder", "HeadingElement")
    LinkElement = new_state.apps.get_model("builder", "LinkElement")
    TextElement = new_state.apps.get_model("builder", "TextElement")
    ImageElement = new_state.apps.get_model("builder", "ImageElement")
    TableElement = new_state.apps.get_model("builder", "TableElement")
    FormContainerElement = new_state.apps.get_model("builder", "FormContainerElement")

    heading = HeadingElement.objects.get(page__builder_id=builder.id)
    [button1, button2, button3, button4] = ButtonElement.objects.filter(
        page__builder_id=builder.id
    )
    [link1, link2, link3] = LinkElement.objects.filter(page__builder_id=builder.id)
    text = TextElement.objects.get(page__builder_id=builder.id)
    image = ImageElement.objects.get(page__builder_id=builder.id)
    form = FormContainerElement.objects.get(page__builder_id=builder.id)
    table = TableElement.objects.get(page__builder_id=builder.id)

    assert heading.styles == {
        "typography": {
            "heading_1_text_color": "default",
            "heading_1_text_alignment": "center",
        }
    }
    assert button1.styles == {"button": {"button_alignment": "right"}}
    assert button2.styles == {
        "button": {
            "button_alignment": "right",
            "button_background_color": "#CCCCCCCC",
            "button_hover_background_color": "#dbdbdbcc",
        }
    }
    assert button3.styles == {
        "button": {
            "button_background_color": "secondary",
            "button_hover_background_color": "#56c37aff",
        }
    }
    assert button4.styles == {
        "button": {
            "button_background_color": "blue",
            "button_hover_background_color": "blue",
        }
    }
    assert link1.styles == {
        "button": {
            "button_alignment": "right",
            "button_background_color": "#CCCC00CC",
            "button_hover_background_color": "#dbdb4ccc",
        }
    }
    assert link2.styles == {
        "link": {"link_text_alignment": "right"},
        "button": {
            "button_background_color": "#CCCC00CC",
            "button_hover_background_color": "#dbdb4ccc",
        },
    }
    assert link3.styles == {
        "button": {
            "button_background_color": "border",
            "button_hover_background_color": "#56c37aff",
        },
    }
    assert text.styles == {"typography": {"body_text_alignment": "right"}}
    assert image.styles == {
        "image": {
            "image_alignment": "center",
            "image_max_width": 50,
            "image_constraint": "full-width",
            "image_max_height": 50,
        }
    }
    assert form.styles == {"button": {"button_alignment": "right"}}
    assert table.styles == {"button": {"button_alignment": "center"}}


@pytest.mark.once_per_day_in_ci
# You must add --run-once-per-day-in-ci to execute this test
def test_0069_0070_existing_elements_keep_previous_rendering(
    migrator, teardown_table_metadata
):
    """
    Existing Column and Menu rows must keep rendering exactly as they did before
    the responsive layout fields were added: the layout defaults leave the desktop
    grid untouched and existing menus stay expanded on desktop.
    """

    migrate_from = [
        ("builder", "0068_jadawel_rename_local_jadawel_models"),
    ]
    migrate_to = [
        ("builder", "0070_columnelement_layout_options"),
    ]

    old_state = migrator.migrate(migrate_from)

    ContentType = old_state.apps.get_model("contenttypes", "ContentType")
    Workspace = old_state.apps.get_model("core", "Workspace")
    Builder = old_state.apps.get_model("builder", "Builder")
    Page = old_state.apps.get_model("builder", "Page")
    ColumnElement = old_state.apps.get_model("builder", "ColumnElement")
    MenuElement = old_state.apps.get_model("builder", "MenuElement")

    workspace = Workspace.objects.create(name="Workspace")
    builder = Builder.objects.create(
        order=2,
        name="Builder",
        workspace=workspace,
        content_type=ContentType.objects.get_for_model(Builder),
    )
    page = Page.objects.create(order=2, builder=builder, name="Page", path="page/")

    # These rows are created before the new columns exist, exactly like a page
    # authored on the previous release.
    column = ColumnElement.objects.create(
        order=1,
        page=page,
        column_amount=3,
        column_gap=20,
        content_type=ContentType.objects.get_for_model(ColumnElement),
    )
    menu = MenuElement.objects.create(
        order=2,
        page=page,
        orientation="horizontal",
        alignment="left",
        content_type=ContentType.objects.get_for_model(MenuElement),
    )

    new_state = migrator.migrate(migrate_to)

    ColumnElement = new_state.apps.get_model("builder", "ColumnElement")
    MenuElement = new_state.apps.get_model("builder", "MenuElement")

    migrated_column = ColumnElement.objects.get(id=column.id)
    assert migrated_column.layout_type == "auto"
    assert migrated_column.column_weights == []
    # Desktop and tablet keep the previous side-by-side layout; only the
    # smartphone falls back to stacking, which is the upstream intent.
    assert migrated_column.column_stacking == {
        "smartphone": "stacked",
        "tablet": "horizontal",
        "desktop": "horizontal",
    }

    migrated_menu = MenuElement.objects.get(id=menu.id)
    assert migrated_menu.variant == {
        "smartphone": "compact",
        "tablet": "compact",
        "desktop": "expanded",
    }


@pytest.mark.once_per_day_in_ci
# You must add --run-once-per-day-in-ci to execute this test
def test_0072_existing_apps_and_the_old_version_keep_working(
    migrator, teardown_table_metadata
):
    old_state = migrator.migrate(
        [("builder", "0071_pagethemeconfigblock_page_direction")]
    )

    ContentType = old_state.apps.get_model("contenttypes", "ContentType")
    Workspace = old_state.apps.get_model("core", "Workspace")
    Builder = old_state.apps.get_model("builder", "Builder")
    OldPage = old_state.apps.get_model("builder", "Page")
    OldAction = old_state.apps.get_model("builder", "NotificationWorkflowAction")
    builder = Builder.objects.create(
        order=1,
        name="Builder",
        workspace=Workspace.objects.create(name="Workspace"),
        content_type=ContentType.objects.get_for_model(Builder),
    )
    page = OldPage.objects.create(order=1, builder=builder, name="Page", path="/page")
    action_values = {
        "page": page,
        "event": "click",
        "content_type": ContentType.objects.get_for_model(OldAction),
    }
    action = OldAction.objects.create(order=1, **action_values)

    new_state = migrator.migrate([("builder", "0072_builder_undo_and_trash")])

    Page = new_state.apps.get_model("builder", "Page")
    Action = new_state.apps.get_model("builder", "BuilderWorkflowAction")
    assert Page.objects.get(id=page.id).trashed is False
    assert Action.objects.get(id=action.id).trashed is False

    # The version that is still running during a deploy doesn't know the new column.
    written_by_old_version = OldAction.objects.create(order=2, **action_values)
    assert Action.objects.get(id=written_by_old_version.id).trashed is False

    # A name and a path are free again once their page is in the trash.
    with pytest.raises(IntegrityError), transaction.atomic():
        Page.objects.create(order=2, builder_id=builder.id, name="Page", path="/other")
    with pytest.raises(IntegrityError), transaction.atomic():
        Page.objects.create(order=2, builder_id=builder.id, name="Other", path="/page")
    Page.objects.filter(id=page.id).update(trashed=True)
    Page.objects.create(order=2, builder_id=builder.id, name="Page", path="/page")
