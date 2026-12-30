"""A guest sees the views of their tables, and nothing of the fields hidden from them.

Reading a granted table goes through its views, so an empty listing was an empty table.
A view also carries filters, sorts, colorings and a public link that can point at fields
the guest may not see (docs/TABLE_LEVEL_ACCESS_PLAN.md).
"""

import json
from datetime import datetime, timezone

from django.contrib.auth.models import AnonymousUser
from django.db import connection
from django.shortcuts import reverse
from django.test.utils import CaptureQueriesContext

import pytest
from rest_framework.status import (
    HTTP_200_OK,
    HTTP_401_UNAUTHORIZED,
    HTTP_404_NOT_FOUND,
)

from arabase.mcp.page import services as page_services
from arabase.sanad.tools import SanadEndpoint
from arabase.sanad.tools import page as sanad_page
from arabase.table_access.constants import WORKSPACE_USER_PERMISSION_GUEST
from arabase.table_access.models import TableAccessLevel, TableGrant
from jadawel.contrib.database.fields.handler import FieldHandler
from jadawel.contrib.database.fields.models import Field
from jadawel.contrib.database.views.handler import ViewHandler
from jadawel.contrib.database.views.models import View
from jadawel.contrib.database.views.operations import ListViewsOperationType
from jadawel.core.handler import CoreHandler
from jadawel.core.last_viewed.models import UserLastViewedItem

SECRET = "zzsecret"
INCLUDE = "?include=filters,sortings,decorations,group_bys,default_row_values"


class Setup:
    """
    One granted table with a formula that reads out of a table that isn't granted, and
    another table of the same database.
    """

    def __init__(self, data_fixture, level):
        self.data_fixture = data_fixture
        self.admin, self.admin_token = data_fixture.create_user_and_token()
        self.workspace = data_fixture.create_workspace(user=self.admin)
        self.database = data_fixture.create_database_application(
            workspace=self.workspace
        )
        self.table = data_fixture.create_database_table(database=self.database)
        self.secret_table = data_fixture.create_database_table(database=self.database)
        self.name = data_fixture.create_text_field(
            table=self.table, name="Name", primary=True
        )
        data_fixture.create_text_field(
            table=self.secret_table, name="Name", primary=True
        )
        self.guest, self.token = data_fixture.create_user_and_token()
        workspace_user = data_fixture.create_user_workspace(
            workspace=self.workspace,
            user=self.guest,
            permissions=WORKSPACE_USER_PERMISSION_GUEST,
        )
        TableGrant.objects.create(
            workspace_user=workspace_user, table=self.table, level=level
        )
        self.view = data_fixture.create_grid_view(table=self.table, name="Granted")
        self.secret_view = data_fixture.create_grid_view(
            table=self.secret_table, name="Other"
        )

    def add_hidden_fields(self):
        def create(type_name, **values):
            return FieldHandler().create_field(
                self.admin, self.table, type_name, **values
            )

        self.link = create("link_row", name="Link", link_row_table=self.secret_table)
        self.formula = create(
            "formula", name="Formula", formula="join(lookup('Link', 'Name'), ',')"
        )


@pytest.fixture(params=[TableAccessLevel.VIEWER, TableAccessLevel.EDITOR])
def setup(request, data_fixture):
    return Setup(data_fixture, request.param)


@pytest.fixture
def get(api_client, setup):
    def _get(url_name, query="", token=None, **kwargs):
        return api_client.get(
            reverse(url_name, kwargs=kwargs) + query,
            HTTP_AUTHORIZATION=f"JWT {token or setup.token}",
        )

    return _get


# -- which views ---------------------------------------------------------------


@pytest.mark.django_db
def test_a_guest_lists_the_views_of_a_granted_table(get, setup):
    gallery = setup.data_fixture.create_gallery_view(table=setup.table)

    response = get("api:database:views:list", table_id=setup.table.id)

    assert response.status_code == HTTP_200_OK
    assert {view["id"] for view in response.json()} == {setup.view.id, gallery.id}


@pytest.mark.django_db
def test_a_guest_does_not_list_the_views_of_another_table(get, setup):
    response = get("api:database:views:list", table_id=setup.secret_table.id)

    assert response.status_code == HTTP_401_UNAUTHORIZED


@pytest.mark.django_db
def test_a_guest_opens_only_a_view_of_a_granted_table(get, setup):
    assert (
        get("api:database:views:item", view_id=setup.view.id).status_code == HTTP_200_OK
    )
    assert (
        get("api:database:views:item", view_id=setup.secret_view.id).status_code
        == HTTP_401_UNAUTHORIZED
    )


@pytest.mark.django_db
def test_workspace_wide_listings_have_only_granted_views(setup):
    handler = ViewHandler()

    listed = handler.list_workspace_views(setup.guest, setup.workspace)
    assert [view.id for view in listed] == [setup.view.id]

    # Several workspaces at once: a member's own one is not restricted.
    own_workspace = setup.data_fixture.create_workspace(user=setup.guest)
    own_view = setup.data_fixture.create_grid_view(
        table=setup.data_fixture.create_database_table(
            database=setup.data_fixture.create_database_application(
                workspace=own_workspace
            )
        )
    )
    listed = CoreHandler().filter_queryset_for_workspaces(
        setup.guest,
        ListViewsOperationType.type,
        View.objects.all(),
        [setup.workspace, own_workspace],
    )
    assert {view.id for view in listed} == {setup.view.id, own_view.id}

    assert handler.get_views_order(setup.guest, setup.table, "collaborative") == [
        setup.view.id
    ]


@pytest.mark.django_db
def test_recently_viewed_has_only_granted_views(get, setup):
    # The grant of the other table was taken back after it was looked at.
    for view in (setup.view, setup.secret_view):
        UserLastViewedItem.objects.create(
            user=setup.guest,
            item_type="database_view",
            item_id=view.id,
            application=setup.database,
            workspace=setup.workspace,
            last_viewed=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )

    response = get("api:last_viewed:items")

    assert response.status_code == HTTP_200_OK
    assert [item["item"]["id"] for item in response.json()["results"]] == [
        setup.view.id
    ]


@pytest.mark.django_db
def test_a_guest_without_the_grant_sees_no_views(setup):
    TableGrant.objects.all().delete()

    assert list(ViewHandler().list_workspace_views(setup.guest, setup.workspace)) == []


@pytest.mark.django_db
def test_other_listings_stay_empty_for_a_guest(setup):
    """Only what was reviewed is listed."""

    listed = CoreHandler().filter_queryset(
        setup.guest,
        "database.table.list_fields",
        Field.objects.filter(table=setup.table),
        workspace=setup.workspace,
    )
    assert not listed.exists()


# -- what a view tells ---------------------------------------------------------


@pytest.fixture
def configured(setup, data_fixture):
    """A public view that uses the hidden formula in every way a view can."""

    setup.add_hidden_fields()
    setup.view.public = True
    setup.view.save()
    view = setup.view
    setup.filters = {}
    setup.sorts = {}
    setup.group_bys = {}
    for name, field in (("visible", setup.name), ("hidden", setup.formula)):
        value = "visible" if name == "visible" else SECRET
        setup.filters[name] = data_fixture.create_view_filter(
            view=view, field=field, type="contains", value=value
        )
        setup.sorts[name] = data_fixture.create_view_sort(view=view, field=field)
        setup.group_bys[name] = data_fixture.create_view_group_by(
            view=view, field=field
        )
        data_fixture.create_view_decoration(
            view=view,
            type="left_border_color",
            value_provider_type="conditional_color",
            value_provider_conf={
                "colors": [
                    {
                        "id": name,
                        "color": "red",
                        "operator": "AND",
                        "filters": [
                            {
                                "id": name,
                                "field": field.id,
                                "type": "contains",
                                "value": value,
                            }
                        ],
                        "filter_groups": [],
                    }
                ]
            },
        )
    return setup


@pytest.fixture(params=["list", "item"])
def read_view(request, get, setup):
    """The view as the listing and as the page of one view give it."""

    def _read_view(view, token=None):
        if request.param == "item":
            response = get(
                "api:database:views:item", INCLUDE, token=token, view_id=view.id
            )
            assert response.status_code == HTTP_200_OK
            return response.json()
        response = get(
            "api:database:views:list", INCLUDE, token=token, table_id=view.table_id
        )
        assert response.status_code == HTTP_200_OK
        return next(item for item in response.json() if item["id"] == view.id)

    return _read_view


@pytest.mark.django_db
def test_a_view_does_not_tell_what_it_does_with_a_hidden_field(read_view, configured):
    view = read_view(configured.view)

    assert SECRET not in json.dumps(view)
    assert [f["field"] for f in view["filters"]] == [configured.name.id]
    assert [s["field"] for s in view["sortings"]] == [configured.name.id]
    assert [g["field"] for g in view["group_bys"]] == [configured.name.id]
    assert len(view["decorations"]) == 1


@pytest.mark.django_db
def test_a_member_still_gets_the_whole_view(read_view, configured):
    view = read_view(configured.view, token=configured.admin_token)

    for key in ("filters", "sortings", "group_bys", "decorations"):
        assert len(view[key]) == 2, key
    assert view["public"] is True
    assert view["slug"] == configured.view.slug


@pytest.mark.django_db
def test_the_public_link_is_kept_from_a_guest_who_would_see_more_by_it(
    read_view, configured
):
    """The public page shows the same fields to everyone, also hidden ones."""

    view = read_view(configured.view)

    assert view["slug"] is None
    assert view["public"] is False


@pytest.mark.django_db
def test_a_guest_who_sees_every_field_gets_the_public_link(read_view, setup):
    setup.view.public = True
    setup.view.save()

    view = read_view(setup.view)

    assert view["slug"] == setup.view.slug
    assert view["public"] is True


@pytest.mark.django_db
def test_the_public_link_is_not_told_by_the_assistant_either(configured):
    page = ViewHandler().create_view(
        configured.admin, configured.table, "html_page", name="Page", public=True
    )
    endpoint = SanadEndpoint(configured.guest, configured.workspace)
    answers = [
        page_services.list_page_views(
            configured.guest, configured.workspace, configured.table.id
        ),
        page_services.get_page_view(
            configured.guest, configured.workspace, page.id, endpoint=endpoint
        ),
        sanad_page.get_page_view(
            endpoint, sanad_page.GetPageViewInput(view_id=page.id)
        ),
    ]

    assert page.slug not in json.dumps(answers, default=str)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "items,url,item_url,item_kwarg",
    [
        ("filters", "list_filters", "filter_item", "view_filter_id"),
        ("sorts", "list_sortings", "sort_item", "view_sort_id"),
        ("group_bys", "list_group_bys", "group_by_item", "view_group_by_id"),
    ],
)
def test_items_on_a_hidden_field_do_not_exist_for_a_guest(
    get, configured, items, url, item_url, item_kwarg
):
    visible, hidden = getattr(configured, items).values()

    def ids(token):
        response = get(
            f"api:database:views:{url}", token=token, view_id=configured.view.id
        )
        assert response.status_code == HTTP_200_OK
        return {item["id"] for item in response.json()}

    def status(item, token):
        return get(
            f"api:database:views:{item_url}", token=token, **{item_kwarg: item.id}
        ).status_code

    assert ids(configured.token) == {visible.id}
    assert ids(configured.admin_token) == {visible.id, hidden.id}
    assert status(visible, configured.token) == HTTP_200_OK
    assert status(hidden, configured.token) == HTTP_404_NOT_FOUND
    assert status(hidden, configured.admin_token) == HTTP_200_OK


@pytest.mark.django_db
def test_field_options_leave_hidden_fields_out(get, configured):
    form = configured.data_fixture.create_form_view(table=configured.table)
    other = configured.data_fixture.create_text_field(table=configured.table)
    option = configured.data_fixture.create_form_view_field_option(
        form, other, show_when_matching_conditions=True
    )
    for field, value in ((configured.name, "visible"), (configured.formula, SECRET)):
        configured.data_fixture.create_form_view_field_options_condition(
            field_option=option, field=field, type="contains", value=value
        )

    def options(view, token=None):
        response = get("api:database:views:field_options", token=token, view_id=view.id)
        assert response.status_code == HTTP_200_OK
        return response.json()["field_options"]

    visible = {str(configured.name.id), str(other.id)}
    for view in (configured.view, form):
        assert set(options(view)) == visible
        assert len(options(view, configured.admin_token)) > len(visible)
    conditions = options(form)[str(other.id)]["conditions"]
    assert [condition["value"] for condition in conditions] == ["visible"]
    conditions = options(form, configured.admin_token)[str(other.id)]["conditions"]
    assert len(conditions) == 2


@pytest.mark.django_db
def test_a_hidden_cover_image_is_not_named(read_view, configured):
    gallery = configured.data_fixture.create_gallery_view(
        table=configured.table, card_cover_image_field=configured.formula
    )

    assert read_view(gallery)["card_cover_image_field"] is None
    assert (
        read_view(gallery, configured.admin_token)["card_cover_image_field"]
        == configured.formula.id
    )


@pytest.mark.django_db
def test_listing_more_views_costs_no_more_queries(get, configured):
    def queries():
        with CaptureQueriesContext(connection) as captured:
            get("api:database:views:list", INCLUDE, table_id=configured.table.id)
        return len(captured)

    queries()
    before = queries()
    for _ in range(3):
        configured.data_fixture.create_grid_view(table=configured.table)
    assert queries() == before


@pytest.mark.django_db
def test_a_visitor_without_an_account_is_not_a_guest(setup):
    from arabase.table_access.realtime import get_guest_restriction

    assert get_guest_restriction(AnonymousUser(), setup.table) is None
