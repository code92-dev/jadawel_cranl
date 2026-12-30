"""A signed-out visitor gets no rows from a filter on who is signed in."""

from types import SimpleNamespace

from django.contrib.auth.models import AnonymousUser
from django.http import HttpRequest
from django.urls import reverse

import pytest

from arabase.builder.signed_out_filters import matches_nothing_for_visitor
from jadawel.contrib.builder.data_sources.builder_dispatch_context import (
    BuilderDispatchContext,
)
from jadawel.contrib.builder.data_sources.handler import DataSourceHandler
from jadawel.core.user_sources.user_source_user import UserSourceUser


@pytest.fixture
def app(api_client, data_fixture):
    user = data_fixture.create_user()
    workspace = data_fixture.create_workspace(user=user)
    table, fields, rows = data_fixture.build_table(
        user=user,
        database=data_fixture.create_database_application(workspace=workspace),
        columns=[("Email", "text"), ("Title", "text")],
        rows=[["a@x.test 0", "one"], ["b@x.test", "two"], ["public", "three"]],
    )
    builder = data_fixture.create_builder_application(user=user, workspace=workspace)
    published = data_fixture.create_builder_application(workspace=None)
    data_fixture.create_builder_custom_domain(builder=builder, published_to=published)
    page = data_fixture.create_builder_page(builder=published)
    integration = data_fixture.create_local_jadawel_integration(
        user=user, application=builder
    )

    class App:
        email, title = fields

        def data_source(self, *filters, kind="list_rows", **kwargs):
            data_source = getattr(
                data_fixture, f"create_builder_local_jadawel_{kind}_data_source"
            )(user=user, page=page, integration=integration, table=table, **kwargs)
            for order, (field, filter_type, value) in enumerate(filters):
                data_fixture.create_local_jadawel_table_service_filter(
                    service=data_source.service,
                    field=field,
                    type=filter_type,
                    value=value,
                    value_is_formula=True,
                    order=order,
                )
            row = "0." if kind == "list_rows" else ""
            for field in fields:
                data_fixture.create_builder_heading_element(
                    page=page,
                    value=f"get('data_source.{data_source.id}.{row}{field.db_column}')",
                )
            return data_source

        def titles(self, data_source):
            """The titles a signed-out visitor receives."""

            response = api_client.post(
                reverse(
                    "api:builder:domains:public_dispatch_all",
                    kwargs={"page_id": page.id},
                ),
                {},
                format="json",
            )
            assert response.status_code == 200
            result = response.json()[str(data_source.id)]
            if "results" in result:
                return [row["Title"] for row in result["results"]]
            return result.get("Title", result.get("_error"))

        def titles_signed_in(self, data_source, email):
            """
            The titles a signed-in visitor receives. This build has no user source to
            sign in with, so the visitor is put on the request directly.
            """

            request = HttpRequest()
            request.user_source_user = UserSourceUser(None, None, 1, "Visitor", email)
            result = DataSourceHandler().dispatch_data_source(
                data_source,
                BuilderDispatchContext(
                    request, page, only_expose_public_allowed_properties=False
                ),
            )
            return [row["Title"] for row in result["results"]]

    return App()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "detail,filter_type",
    [
        ("email", "equal"),
        ("email", "contains"),
        ("email", "contains_not"),
        ("username", "equal"),
        ("role", "equal"),
        # The id of a signed-out visitor is 0, which isn't empty.
        ("id", "equal"),
        ("id", "contains"),
        ("id", "not_equal"),
        ("id", "contains_not"),
    ],
)
def test_signed_out_visitor_gets_no_rows(app, detail, filter_type):
    data_source = app.data_source((app.email, filter_type, f"get('user.{detail}')"))

    assert app.titles(data_source) == []


@pytest.mark.django_db
def test_signed_in_visitor_gets_their_rows(app):
    data_source = app.data_source((app.email, "equal", "get('user.email')"))

    assert app.titles_signed_in(data_source, email="b@x.test") == ["two"]


@pytest.mark.django_db
def test_signed_out_visitor_gets_no_rows_from_search(app):
    data_source = app.data_source(search_query="get('user.email')")

    assert app.titles(data_source) == []


@pytest.mark.django_db
def test_signed_out_visitor_gets_no_single_row(app):
    data_source = app.data_source(
        (app.email, "equal", "get('user.email')"), kind="get_row"
    )

    assert app.titles(data_source) not in ("one", "two", "three")


@pytest.mark.django_db
@pytest.mark.parametrize("kind,row", [("list_rows", "0."), ("get_row", "")])
def test_signed_out_visitor_gets_no_rows_through_another_data_source(app, kind, row):
    mine = app.data_source((app.email, "equal", "get('user.email')"), kind=kind)
    related = app.data_source(
        (
            app.title,
            "equal",
            f"get('data_source.{mine.id}.{row}{app.title.db_column}')",
        )
    )

    assert app.titles(related) in ([], "ERROR_SERVICE_IMPROPERLY_CONFIGURED")
    assert app.titles_signed_in(related, email="b@x.test") == ["two"]


@pytest.mark.django_db
def test_other_filter_of_an_or_still_applies(app):
    data_source = app.data_source(
        (app.email, "equal", "get('user.email')"),
        (app.email, "equal", "'public'"),
        filter_type="OR",
    )

    assert app.titles(data_source) == ["three"]


@pytest.mark.django_db
@pytest.mark.parametrize(
    "filter_type,value",
    [
        # An empty value that has nothing to do with the visitor is still skipped.
        ("equal", "''"),
        # The filter has no value, whatever was left in it.
        ("not_empty", "get('user.email')"),
    ],
)
def test_other_empty_filters_are_unchanged(app, filter_type, value):
    data_source = app.data_source((app.email, filter_type, value))

    assert app.titles(data_source) == ["one", "two", "three"]


def test_dashboards_have_no_visitor():
    """Their requests carry a signed-out visitor as well, but there is no page."""

    request = HttpRequest()
    request.user_source_user = AnonymousUser()
    context = SimpleNamespace(request=request)

    assert not matches_nothing_for_visitor("get('user.email')", "", context)


@pytest.mark.django_db
def test_detail_of_the_visitor_inside_other_text(app):
    data_source = app.data_source(
        (app.email, "contains_not", "concat('user:', get('user.email'))")
    )

    assert app.titles(data_source) == []


@pytest.mark.django_db
def test_own_value_for_signed_out_visitors_is_used(app):
    data_source = app.data_source(
        (
            app.email,
            "equal",
            "if(get('user.is_authenticated'), get('user.email'), 'public')",
        )
    )

    assert app.titles(data_source) == ["three"]
    assert app.titles_signed_in(data_source, email="b@x.test") == ["two"]


@pytest.mark.django_db
def test_signed_in_visitor_without_the_detail_gets_no_rows(app):
    data_source = app.data_source((app.email, "equal", "get('user.email')"))

    assert app.titles_signed_in(data_source, email="") == []


@pytest.mark.django_db
@pytest.mark.parametrize("filter_type", ["not_equal", "contains_not"])
def test_text_around_a_data_source_about_the_visitor(app, filter_type):
    mine = app.data_source((app.email, "equal", "get('user.email')"), kind="get_row")
    value = f"get('data_source.{mine.id}.{app.title.db_column}')"
    others = app.data_source((app.title, filter_type, f"concat({value}, '-x')"))

    assert app.titles(others) in ([], "ERROR_SERVICE_IMPROPERLY_CONFIGURED")


@pytest.mark.django_db
def test_data_source_with_its_own_value_for_signed_out_visitors(app):
    mine = app.data_source(
        (
            app.email,
            "equal",
            "if(get('user.is_authenticated'), get('user.email'), 'public')",
        )
    )
    value = f"get('data_source.{mine.id}.0.{app.title.db_column}')"
    same = app.data_source((app.title, "equal", f"concat({value}, '')"))

    assert app.titles(same) == ["three"]


def test_text_around_an_empty_list_is_nothing_for_a_signed_out_visitor(monkeypatch):
    """However the first data source resolves, its rows are those of the visitor."""

    service = SimpleNamespace(
        get_type=lambda: SimpleNamespace(
            formula_generator=lambda service: iter(["get('user.email')"])
        )
    )
    monkeypatch.setattr(
        DataSourceHandler,
        "get_data_source_with_cache",
        lambda self, page, data_source_id: SimpleNamespace(
            service_id=1, service=SimpleNamespace(specific=service)
        ),
    )
    request = HttpRequest()
    request.user_source_user = AnonymousUser()
    context = SimpleNamespace(
        request=request,
        page=object(),
        cache={"data_source_contents": {5: {"results": [], "has_next_page": False}}},
    )

    formula = "concat(get('data_source.5.0.field_1'), '-x')"
    assert matches_nothing_for_visitor(formula, "-x", context)
    assert not matches_nothing_for_visitor("concat('a', '-x')", "a-x", context)


@pytest.mark.django_db
def test_data_source_with_public_rows_can_be_followed(app):
    """ "Public or mine" finds rows for everyone, so what belongs to them shows."""

    visible = app.data_source(
        (app.email, "equal", "get('user.email')"),
        (app.email, "equal", "'public'"),
        filter_type="OR",
    )
    value = f"get('data_source.{visible.id}.0.{app.title.db_column}')"
    related = app.data_source((app.title, "equal", value))

    assert app.titles(related) == ["three"]


@pytest.mark.django_db
def test_value_left_in_a_filter_without_value_does_not_empty_others(app):
    everyone = app.data_source((app.email, "not_empty", "get('user.email')"))
    value = f"get('data_source.{everyone.id}.0.{app.title.db_column}')"
    related = app.data_source((app.title, "equal", value))

    assert app.titles(related) == ["one"]


@pytest.mark.django_db
@pytest.mark.parametrize("path", [".0.{field}", ".*.{field}", ""])
@pytest.mark.parametrize(
    "mine",
    [
        "get('user.email')",
        "if(get('user.is_authenticated'), get('user.email'), '')",
    ],
)
def test_text_around_a_list_without_rows_for_the_visitor(app, mine, path):
    source = app.data_source((app.email, "equal", mine))
    path = path.format(field=app.title.db_column)
    others = app.data_source(
        (app.title, "not_equal", f"concat(get('data_source.{source.id}{path}'), '-x')")
    )

    assert app.titles(others) == []


@pytest.mark.django_db
def test_own_value_does_not_excuse_an_empty_data_source(app):
    source = app.data_source((app.email, "equal", "get('user.email')"))
    value = f"get('data_source.{source.id}.0.{app.title.db_column}')"
    own = "if(get('user.is_authenticated'), '', '-x')"
    others = app.data_source((app.title, "not_equal", f"concat({value}, {own})"))

    assert app.titles(others) == []


@pytest.mark.django_db
def test_text_around_a_chain_of_data_sources(app):
    first = app.data_source((app.email, "equal", "get('user.email')"))
    title = app.title.db_column
    second = app.data_source(
        (app.title, "equal", f"get('data_source.{first.id}.0.{title}')")
    )
    value = f"get('data_source.{second.id}.0.{title}')"
    third = app.data_source((app.title, "not_equal", f"concat({value}, '-x')"))

    assert app.titles(third) == []
