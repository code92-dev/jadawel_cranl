"""Signing in with a Labib account, and what a pass can't be made to do."""

import time
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.urls import reverse

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from arabase.labib.models import LabibAccount
from jadawel.contrib.database.models import Database
from jadawel.core.handler import CoreHandler
from jadawel.core.models import Workspace
from tests.arabase.labib.helpers import PUBLIC_KEY, make_pass

User = get_user_model()
URL = "api:arabase:labib"
pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def labib(settings):
    cache.clear()
    settings.LABIB_PUBLIC_KEY = PUBLIC_KEY
    settings.LABIB_URL = "https://run.labib.bot"


def _enter(api_client, labib_pass, token=None, **body):
    headers = {"HTTP_AUTHORIZATION": f"JWT {token}"} if token else {}
    return api_client.post(
        reverse(URL), {"labib_pass": labib_pass, **body}, format="json", **headers
    )


def _confirmed(data_fixture, **kwargs):
    user, token = data_fixture.create_user_and_token(**kwargs)
    user.profile.email_verified = True
    user.profile.save()
    return user, token


def test_someone_new_gets_an_account_and_is_signed_in(api_client, mailoutbox):
    response = _enter(api_client, make_pass())
    assert response.status_code == 200, response.json()
    assert response["Cache-Control"] == "no-store"
    body = response.json()
    assert body["ask"] is None
    assert body["email"] == "noura@example.com"
    assert body["redirect_url"] is None

    user = User.objects.get()
    assert user.first_name == "نورة"
    assert not user.has_usable_password()
    assert user.profile.email_verified
    assert user.profile.completed_onboarding
    assert user.profile.language == "ar"
    assert LabibAccount.objects.get().user == user
    assert not mailoutbox

    # The session is a real one.
    response = api_client.get(
        reverse("api:workspaces:list"),
        HTTP_AUTHORIZATION=f"JWT {body['session']['access_token']}",
    )
    assert response.status_code == 200
    response = api_client.post(
        reverse("api:user:token_refresh"),
        {"refresh_token": body["session"]["refresh_token"]},
        format="json",
    )
    assert response.status_code == 200, response.json()


def test_the_same_person_again_gets_the_same_account(api_client):
    _enter(api_client, make_pass())
    # Their address at Labib changed since.
    response = _enter(api_client, make_pass(m="new@example.com"))
    assert response.json()["session"]["user"]["username"] == "noura@example.com"
    assert User.objects.count() == 1


def test_an_account_with_the_same_confirmed_address_is_linked(api_client, data_fixture):
    user, _ = _confirmed(data_fixture, email="noura@example.com")
    response = _enter(api_client, make_pass(m="Noura@Example.com"))
    assert response.json()["session"]["user"]["id"] == user.id
    assert LabibAccount.objects.get().user == user
    assert User.objects.count() == 1


@pytest.mark.parametrize("why", ["unconfirmed", "staff", "two_factor"])
def test_some_accounts_need_their_own_sign_in_first(api_client, data_fixture, why):
    user, token = _confirmed(
        data_fixture, email="noura@example.com", is_staff=why == "staff"
    )
    if why == "unconfirmed":
        user.profile.email_verified = False
        user.profile.save()
    if why == "two_factor":
        data_fixture.configure_totp(user)
    labib_pass = make_pass()

    body = _enter(api_client, labib_pass).json()
    assert body["ask"] == "sign_in"
    assert body["session"] is None
    assert not LabibAccount.objects.exists()

    # Having signed in there, the same pass goes on.
    body = _enter(api_client, labib_pass, token).json()
    assert body["ask"] is None
    assert body["session"] is None
    assert LabibAccount.objects.get().user == user


def test_a_linked_staff_account_still_needs_its_own_sign_in(api_client, data_fixture):
    user, _ = _confirmed(data_fixture, email="noura@example.com", is_staff=True)
    LabibAccount.objects.create(user=user, labib_id="acct_00000001")
    assert _enter(api_client, make_pass()).json()["ask"] == "sign_in"


def test_a_pass_never_touches_the_account_someone_is_signed_in_to(
    api_client, data_fixture
):
    other, token = _confirmed(data_fixture, email="someone@example.com")
    labib_pass = make_pass()
    body = _enter(api_client, labib_pass, token).json()
    assert body["ask"] == "switch"
    assert body["email"] == "noura@example.com"
    assert body["session"] is None
    assert User.objects.count() == 1

    body = _enter(api_client, labib_pass, token, switch=True).json()
    assert body["session"]["user"]["username"] == "noura@example.com"
    assert not LabibAccount.objects.filter(user=other).exists()


def test_a_pass_works_once(api_client):
    labib_pass = make_pass()
    assert _enter(api_client, labib_pass).status_code == 200
    response = _enter(api_client, labib_pass)
    assert response.status_code == 400
    assert response.json()["error"] == "ERROR_LABIB_PASS_INVALID"


@pytest.mark.parametrize(
    "bad",
    [
        lambda: make_pass(key=Ed25519PrivateKey.generate()),
        lambda: make_pass(context=b"something-else\n"),
        lambda: make_pass(e=int(time.time()) - 1),
        lambda: make_pass(e=int(time.time()) + 3600),
        lambda: make_pass(e="soon"),
        lambda: make_pass(s=None),
        lambda: make_pass(s="x" * 65),
        lambda: make_pass(i=None),
        lambda: make_pass(m="not an address"),
        lambda: make_pass(m=["a@example.com"]),
        lambda: make_pass(c="short"),
        lambda: make_pass()[:-4],
        lambda: "v2" + make_pass()[2:],
        lambda: "v1..",
        lambda: "v1.é.é",
        lambda: "nonsense",
    ],
)
def test_anything_but_a_good_pass_is_refused(api_client, bad):
    response = _enter(api_client, bad())
    assert response.status_code == 400
    assert response.json()["error"] == "ERROR_LABIB_PASS_INVALID"
    assert not User.objects.exists()


def test_nothing_is_there_while_it_is_off(api_client, settings):
    url = reverse(URL)
    assert api_client.get(url).json() == {
        "sign_in_url": "https://run.labib.bot/jadawel"
    }
    settings.LABIB_PUBLIC_KEY = ""
    assert api_client.get(url).json() == {"sign_in_url": None}
    assert _enter(api_client, make_pass()).status_code == 400


def test_accounts_that_cannot_be_used_or_made(api_client, data_fixture):
    user, _ = _confirmed(data_fixture, email="noura@example.com", is_active=False)
    response = _enter(api_client, make_pass())
    assert response.status_code == 403
    assert response.json()["error"] == "ERROR_LABIB_ACCOUNT_UNAVAILABLE"

    CoreHandler().update_settings(
        data_fixture.create_user(is_staff=True), allow_new_signups=False
    )
    assert _enter(api_client, make_pass(m="new@example.com")).status_code == 403


def test_a_pass_is_good_again_when_what_it_was_for_failed(api_client):
    labib_pass = make_pass()
    with (
        patch(
            "arabase.labib.handler.LabibAccountHandler.create",
            side_effect=RuntimeError("boom"),
        ),
        pytest.raises(RuntimeError),
    ):
        _enter(api_client, labib_pass)
    assert _enter(api_client, labib_pass).status_code == 200


def test_only_someone_new_gets_the_workspace_by_signing_in(api_client, data_fixture):
    _enter(api_client, make_pass())
    workspace = Workspace.objects.get()
    assert workspace.name == "لبيب"
    assert Database.objects.get().workspace == workspace
    _enter(api_client, make_pass())
    assert Workspace.objects.count() == 1

    # Someone who had an account keeps it as it is until they connect Labib.
    _confirmed(data_fixture, email="sara@example.com")
    _enter(api_client, make_pass(s="acc_sara", m="sara@example.com"))
    assert Workspace.objects.count() == 1
