"""
What a caller without a role on the builder's workspace can reach: the editor
endpoints must not answer for a published application, a dispatch needs the
permission to do so, and the page and element visibility limits the actions.
"""

from types import SimpleNamespace

from django.contrib.auth.models import AnonymousUser
from django.http import HttpRequest
from django.urls import reverse

import pytest

from jadawel.contrib.builder.data_sources.builder_dispatch_context import (
    BuilderDispatchContext,
)
from jadawel.contrib.builder.data_sources.service import DataSourceService
from jadawel.contrib.builder.elements.models import Element
from jadawel.contrib.builder.pages.models import Page
from jadawel.contrib.builder.workflow_actions.models import EventTypes
from jadawel.contrib.builder.workflow_actions.service import (
    BuilderWorkflowActionService,
)
from jadawel.core.exceptions import PermissionException
from jadawel.core.user_sources.user_source_user import UserSourceUser


@pytest.fixture
def app(data_fixture):
    """A draft application and its published copy, both reading the same table."""

    user, token = data_fixture.create_user_and_token()
    workspace = data_fixture.create_workspace(user=user)
    database = data_fixture.create_database_application(workspace=workspace)
    table, fields, rows = data_fixture.build_table(
        user=user,
        database=database,
        columns=[("Name", "text"), ("Secret", "text")],
        rows=[["Apple", "s3cret"]],
    )
    builder = data_fixture.create_builder_application(user=user, workspace=workspace)
    published = data_fixture.create_builder_application(workspace=None)
    data_fixture.create_builder_custom_domain(builder=builder, published_to=published)

    result = {
        "user": user,
        "token": token,
        "table": table,
        "fields": fields,
        "rows": rows,
        "builder": builder,
        "published": published,
    }
    for name, application in [("draft", builder), ("public", published)]:
        page = data_fixture.create_builder_page(builder=application)
        integration = data_fixture.create_local_jadawel_integration(
            user=user, authorized_user=user, application=application
        )
        result[f"{name}_page"] = page
        result[f"{name}_integration"] = integration
        result[f"{name}_data_source"] = (
            data_fixture.create_builder_local_jadawel_list_rows_data_source(
                user=user, page=page, integration=integration, table=table
            )
        )
    return result


def create_action(data_fixture, app, page_name="public", element=None, **kwargs):
    action = data_fixture.create_local_jadawel_create_row_workflow_action(
        page=app[f"{page_name}_page"], element=element, user=app["user"], **kwargs
    )
    service = action.service.specific
    service.table = app["table"]
    service.integration = app[f"{page_name}_integration"]
    service.save()
    service.field_mappings.create(field=app["fields"][0], value="'Pear'")
    return action


def dispatch_action(user, action):
    request = HttpRequest()
    request.user = user
    request.user_source_user = user
    return BuilderWorkflowActionService().dispatch_action(
        user, action, BuilderDispatchContext(request, action.page, action)
    )


def create_visitor(app, role):
    """
    A user of the published application. This fork registers no user source type, so
    the user source is a stub.
    """

    user_source = SimpleNamespace(id=1, application_id=app["published"].id)
    return UserSourceUser(user_source, None, 1, "Visitor", "v@ma.il", role)


def row_count(app):
    return app["table"].get_model().objects.count()


@pytest.mark.django_db
@pytest.mark.parametrize("anonymous", [True, False])
def test_editor_dispatch_refuses_published_application(
    api_client, data_fixture, app, anonymous
):
    headers = (
        {}
        if anonymous
        else {"HTTP_AUTHORIZATION": f"JWT {data_fixture.create_user_and_token()[1]}"}
    )
    responses = [
        api_client.post(
            reverse(
                "api:builder:data_source:dispatch",
                kwargs={"data_source_id": app["public_data_source"].id},
            ),
            {},
            format="json",
            **headers,
        ),
        api_client.post(
            reverse(
                "api:builder:data_source:dispatch-all",
                kwargs={"page_id": app["public_page"].id},
            ),
            {},
            format="json",
            **headers,
        ),
    ]
    for response in responses:
        assert "s3cret" not in response.content.decode()
        assert response.status_code == 401


@pytest.mark.django_db
def test_editor_lists_refuse_published_application(api_client, data_fixture, app):
    create_action(data_fixture, app)
    for name in [
        "api:builder:element:list",
        "api:builder:data_source:list",
        "api:builder:workflow_action:list",
    ]:
        published = reverse(name, kwargs={"page_id": app["public_page"].id})
        assert api_client.get(published).status_code == 401, name

        draft = reverse(name, kwargs={"page_id": app["draft_page"].id})
        response = api_client.get(draft, HTTP_AUTHORIZATION=f"JWT {app['token']}")
        assert response.status_code == 200, name


@pytest.mark.django_db
def test_public_endpoints_still_answer_for_published_application(
    api_client, data_fixture, app
):
    data_source = app["public_data_source"]
    data_fixture.create_builder_heading_element(
        page=app["public_page"],
        value=f"get('data_source.{data_source.id}.0.{app['fields'][0].db_column}')",
    )
    response = api_client.post(
        reverse(
            "api:builder:domains:public_dispatch",
            kwargs={"data_source_id": data_source.id},
        ),
        {},
        format="json",
    )
    assert response.status_code == 200
    assert response.json()["results"][0]["Name"] == "Apple"
    assert "s3cret" not in response.content.decode()

    for name in ["list_elements", "list_data_sources", "list_workflow_actions"]:
        url = reverse(
            f"api:builder:domains:{name}", kwargs={"page_id": app["public_page"].id}
        )
        assert api_client.get(url).status_code == 200, name


@pytest.mark.django_db
def test_dispatch_data_sources_needs_the_permission(data_fixture, app):
    request = HttpRequest()
    context = BuilderDispatchContext(
        request, app["draft_page"], only_expose_public_allowed_properties=False
    )
    service = DataSourceService()
    for stranger in [AnonymousUser(), data_fixture.create_user()]:
        with pytest.raises(PermissionException):
            service.dispatch_page_data_sources(stranger, app["draft_page"], context)
        with pytest.raises(PermissionException):
            service.dispatch_data_source(stranger, app["draft_data_source"], context)

    result = service.dispatch_page_data_sources(app["user"], app["draft_page"], context)
    assert result[app["draft_data_source"].id]["results"][0]["Secret"] == "s3cret"


@pytest.mark.django_db
def test_record_names_need_the_permission(api_client, data_fixture, app):
    def get_names(data_source, **headers):
        url = reverse(
            "api:builder:data_source:record-names",
            kwargs={"data_source_id": data_source.id},
        )
        return api_client.get(f"{url}?record_ids={app['rows'][0].id}", **headers)

    _, stranger_token = data_fixture.create_user_and_token()
    draft = app["draft_data_source"]
    assert get_names(draft).status_code == 401
    assert (
        get_names(draft, HTTP_AUTHORIZATION=f"JWT {stranger_token}").status_code == 401
    )

    expected = [str(app["rows"][0].id)]
    response = get_names(draft, HTTP_AUTHORIZATION=f"JWT {app['token']}")
    assert list(response.json()) == expected
    # The record selector of a published application uses it too.
    response = get_names(app["public_data_source"])
    assert list(response.json()) == expected


@pytest.mark.django_db
def test_dispatch_action_follows_element_visibility(data_fixture, app):
    visitor = create_visitor(app, "member")
    page = app["public_page"]

    hidden_for_anonymous = data_fixture.create_builder_button_element(
        page=page, visibility=Element.VISIBILITY_TYPES.LOGGED_IN
    )
    hidden_parent = data_fixture.create_builder_repeat_element(
        page=page, visibility=Element.VISIBILITY_TYPES.LOGGED_IN
    )
    child_of_hidden = data_fixture.create_builder_button_element(
        page=page, parent_element=hidden_parent
    )
    admins_only = data_fixture.create_builder_button_element(
        page=page,
        visibility=Element.VISIBILITY_TYPES.LOGGED_IN,
        role_type=Element.ROLE_TYPES.DISALLOW_ALL_EXCEPT,
        roles=["admin"],
    )
    visible = data_fixture.create_builder_button_element(page=page)

    # A Jadawel account has no role on a published application, so it is a
    # logged-out visitor there.
    jadawel_user = data_fixture.create_user()
    before = row_count(app)
    for element, actors in [
        (hidden_for_anonymous, [AnonymousUser(), jadawel_user]),
        (child_of_hidden, [AnonymousUser(), jadawel_user]),
        (admins_only, [AnonymousUser(), jadawel_user, visitor]),
    ]:
        action = create_action(data_fixture, app, element=element)
        for actor in actors:
            with pytest.raises(PermissionException):
                dispatch_action(actor, action)
    assert row_count(app) == before

    allowed = [
        (visible, [AnonymousUser(), jadawel_user, visitor]),
        (child_of_hidden, [visitor]),
    ]
    for element, actors in allowed:
        action = create_action(data_fixture, app, element=element)
        for actor in actors:
            dispatch_action(actor, action)
    assert row_count(app) == before + 4


@pytest.mark.django_db
def test_dispatch_action_follows_page_visibility(data_fixture, app):
    member = create_visitor(app, "member")
    admin = create_visitor(app, "admin")
    page = app["public_page"]
    page.visibility = Page.VISIBILITY_TYPES.LOGGED_IN
    page.role_type = Page.ROLE_TYPES.DISALLOW_ALL_EXCEPT
    page.roles = ["admin"]
    page.save()

    before = row_count(app)
    element = data_fixture.create_builder_button_element(page=page)
    for action in [
        create_action(data_fixture, app, element=element),
        # An action of the page itself.
        create_action(data_fixture, app, element=None),
    ]:
        for actor in [AnonymousUser(), member]:
            with pytest.raises(PermissionException):
                dispatch_action(actor, action)
        dispatch_action(admin, action)
    assert row_count(app) == before + 2


@pytest.mark.django_db
def test_after_login_action_of_a_logged_out_form_can_be_dispatched(data_fixture, app):
    visitor = create_visitor(app, "member")
    login_form = data_fixture.create_builder_button_element(
        page=app["public_page"], visibility=Element.VISIBILITY_TYPES.NOT_LOGGED
    )
    before = row_count(app)

    click = create_action(data_fixture, app, element=login_form, event=EventTypes.CLICK)
    with pytest.raises(PermissionException):
        dispatch_action(visitor, click)

    after_login = create_action(
        data_fixture, app, element=login_form, event=EventTypes.AFTER_LOGIN
    )
    dispatch_action(visitor, after_login)
    assert row_count(app) == before + 1


@pytest.mark.django_db
def test_editor_can_dispatch_the_action_of_a_hidden_element_in_the_draft(
    data_fixture, app
):
    element = data_fixture.create_builder_button_element(
        page=app["draft_page"], visibility=Element.VISIBILITY_TYPES.NOT_LOGGED
    )
    before = row_count(app)
    action = create_action(data_fixture, app, page_name="draft", element=element)
    dispatch_action(app["user"], action)
    assert row_count(app) == before + 1


@pytest.mark.django_db
def test_hidden_element_cannot_refine_a_public_data_source(
    api_client, data_fixture, app
):
    data_source = app["public_data_source"]
    secret = app["fields"][1].db_column

    def search(visibility):
        element = data_fixture.create_builder_table_element(
            page=app["public_page"],
            data_source=data_source,
            visibility=visibility,
            fields=[],
        )
        element.property_options.create(schema_property=secret, searchable=True)
        url = reverse(
            "api:builder:domains:public_dispatch",
            kwargs={"data_source_id": data_source.id},
        )
        return api_client.post(
            f"{url}?search_query=s3cret",
            {"metadata": {"data_source": {"element": element.id}}},
            format="json",
        )

    response = search(Element.VISIBILITY_TYPES.LOGGED_IN)
    assert response.status_code == 400
    assert "is not available for the dispatched element" in response.content.decode()

    assert search(Element.VISIBILITY_TYPES.ALL).status_code == 200


@pytest.mark.django_db
def test_services_cannot_use_an_integration_of_another_application(
    api_client, data_fixture, app
):
    """
    A service without an integration accepted any integration id, so it could read
    with the account, or send with the credentials, of another workspace.
    """

    attacker, token = data_fixture.create_user_and_token()
    builder = data_fixture.create_builder_application(user=attacker)
    page = data_fixture.create_builder_page(builder=builder)
    element = data_fixture.create_builder_button_element(page=page)
    own = data_fixture.create_local_jadawel_integration(
        user=attacker, authorized_user=attacker, application=builder
    )
    headers = {"format": "json", "HTTP_AUTHORIZATION": f"JWT {token}"}
    foreign_id = app["draft_integration"].id

    data_sources = reverse("api:builder:data_source:list", kwargs={"page_id": page.id})
    service = {"type": "local_jadawel_list_rows"}
    response = api_client.post(
        data_sources, {**service, "integration_id": foreign_id}, **headers
    )
    assert response.status_code == 400, response.json()

    response = api_client.post(data_sources, service, **headers)
    assert response.status_code == 200, response.json()
    data_source = reverse(
        "api:builder:data_source:item",
        kwargs={"data_source_id": response.json()["id"]},
    )
    response = api_client.patch(data_source, {"integration_id": foreign_id}, **headers)
    assert response.status_code == 400, response.json()
    response = api_client.patch(data_source, {"integration_id": own.id}, **headers)
    assert response.status_code == 200, response.json()

    actions = reverse("api:builder:workflow_action:list", kwargs={"page_id": page.id})
    upsert = {"type": "local_jadawel_upsert_row"}
    action = {"type": "create_row", "event": "click", "element_id": element.id}
    response = api_client.post(
        actions,
        {**action, "service": {**upsert, "integration_id": foreign_id}},
        **headers,
    )
    assert response.status_code == 400, response.json()
    response = api_client.post(
        actions, {**action, "service": {**upsert, "integration_id": own.id}}, **headers
    )
    assert response.status_code == 200, response.json()
    response = api_client.post(actions, action, **headers)
    item = reverse(
        "api:builder:workflow_action:item",
        kwargs={"workflow_action_id": response.json()["id"]},
    )
    response = api_client.patch(
        item, {"service": {**upsert, "integration_id": foreign_id}}, **headers
    )
    assert response.status_code == 400, response.json()
