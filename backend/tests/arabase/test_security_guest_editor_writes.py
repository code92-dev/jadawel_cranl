"""An editor guest writes the cells they can see, and only those.

`TableAccessLevel.EDITOR` promises editing rows, but writing a cell also needs
`write_values` on the field. The fields that are hidden from the guest must be refused
on every path that writes rows.
"""

from django.shortcuts import reverse

import pytest
from rest_framework.status import HTTP_200_OK, HTTP_401_UNAUTHORIZED

from arabase.table_access.constants import WORKSPACE_USER_PERMISSION_GUEST
from arabase.table_access.models import TableAccessLevel, TableGrant
from jadawel.contrib.database.fields.handler import FieldHandler
from jadawel.contrib.database.rows.actions import (
    UpdateRowActionType,
    UpdateRowsActionType,
)
from jadawel.contrib.database.rows.handler import RowHandler
from jadawel.core.action.models import Action
from jadawel.core.cache import local_cache
from jadawel.core.exceptions import PermissionException
from jadawel.core.models import WorkspaceUser


class Setup:
    def __init__(self, data_fixture, level=TableAccessLevel.EDITOR):
        self.admin = data_fixture.create_user()
        workspace = data_fixture.create_workspace(user=self.admin)
        database = data_fixture.create_database_application(workspace=workspace)
        self.table = data_fixture.create_database_table(database=database)
        self.secret = data_fixture.create_database_table(database=database)
        self.name = data_fixture.create_text_field(
            table=self.table, name="Name", primary=True
        )
        data_fixture.create_text_field(table=self.secret, name="Name", primary=True)
        self.link = FieldHandler().create_field(
            self.admin, self.table, "link_row", name="Link", link_row_table=self.secret
        )
        self.secret_row = RowHandler().create_row(self.admin, self.secret, {})
        self.row = RowHandler().create_row(self.admin, self.table, {})
        self.guest, token = data_fixture.create_user_and_token(session_id="s")
        self.workspace_user = data_fixture.create_user_workspace(
            workspace=workspace,
            user=self.guest,
            permissions=WORKSPACE_USER_PERMISSION_GUEST,
        )
        TableGrant.objects.create(
            workspace_user=self.workspace_user, table=self.table, level=level
        )
        self.headers = {"HTTP_AUTHORIZATION": f"JWT {token}"}
        self.visible = {f"field_{self.name.id}": "typed"}
        self.hidden = {f"field_{self.link.id}": [self.secret_row.id]}

    def requests(self, api_client, values):
        """Every way to write rows, as (method, url, body)."""

        table = {"table_id": self.table.id}
        list_url = reverse("api:database:rows:list", kwargs=table)
        batch_url = reverse("api:database:rows:batch", kwargs=table)
        item_url = reverse(
            "api:database:rows:item", kwargs={**table, "row_id": self.row.id}
        )
        return [
            (api_client.post, list_url, values),
            (api_client.patch, item_url, values),
            (api_client.post, batch_url, {"items": [values]}),
            (api_client.patch, batch_url, {"items": [{"id": self.row.id, **values}]}),
        ]


def send(setup, request):
    method, url, body = request
    return method(url, body, format="json", **setup.headers)


@pytest.mark.django_db
@pytest.mark.parametrize("request_index", range(4))
def test_an_editor_guest_writes_visible_cells_only(
    api_client, data_fixture, request_index
):
    setup = Setup(data_fixture)

    response = send(setup, setup.requests(api_client, setup.visible)[request_index])
    assert response.status_code == HTTP_200_OK, response.json()
    model = setup.table.get_model()
    assert model.objects.filter(**setup.visible).count() == 1

    # Nothing of a request that also has a hidden field is written.
    values = {f"field_{setup.name.id}": "smuggled", **setup.hidden}
    response = send(setup, setup.requests(api_client, values)[request_index])
    assert response.status_code == HTTP_401_UNAUTHORIZED
    assert not model.objects.filter(**{f"field_{setup.name.id}": "smuggled"}).exists()
    links = getattr(model, f"field_{setup.link.id}").through.objects
    assert not links.exists()


@pytest.mark.django_db
@pytest.mark.parametrize("request_index", range(4))
def test_a_viewer_guest_writes_nothing(api_client, data_fixture, request_index):
    setup = Setup(data_fixture, level=TableAccessLevel.VIEWER)
    response = send(setup, setup.requests(api_client, setup.visible)[request_index])
    assert response.status_code == HTTP_401_UNAUTHORIZED


@pytest.mark.django_db
def test_a_guest_cannot_import_rows(data_fixture):
    setup = Setup(data_fixture)
    with pytest.raises(PermissionException):
        RowHandler().import_rows(setup.guest, setup.table, data=[["a"]])


@pytest.mark.django_db
@pytest.mark.parametrize("batch", [False, True])
def test_undo_and_redo_do_not_write_a_field_that_became_hidden(data_fixture, batch):
    """What they did as a member can't be replayed once they are a guest."""

    setup = Setup(data_fixture)
    WorkspaceUser.objects.filter(id=setup.workspace_user.id).update(
        permissions="MEMBER"
    )
    if batch:
        UpdateRowsActionType.do(
            setup.guest, setup.table, [{"id": setup.row.id, **setup.hidden}]
        )
    else:
        UpdateRowActionType.do(
            setup.guest,
            setup.table,
            setup.row.id,
            setup.hidden,
        )
    WorkspaceUser.objects.filter(id=setup.workspace_user.id).update(
        permissions=WORKSPACE_USER_PERMISSION_GUEST
    )
    action_type = UpdateRowsActionType if batch else UpdateRowActionType

    local_cache.clear()
    action = Action.objects.get(type=action_type.type)
    params = action_type.serialized_to_params(action.params)
    for replay in (action_type.undo, action_type.redo):
        with pytest.raises(PermissionException):
            replay(setup.guest, params, action)
