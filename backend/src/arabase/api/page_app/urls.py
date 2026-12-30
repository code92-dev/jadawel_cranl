from django.urls import re_path

from .views import (
    PageAppApproveView,
    PageAppRowListView,
    PageAppRowsView,
    PageAppRowView,
    PageAppView,
    PageAppWithdrawView,
)

app_name = "arabase.api.page_app"

TABLE = r"^(?P<view_id>[0-9]+)/app/tables/(?P<key>[A-Za-z][A-Za-z0-9_-]{0,39})/rows/"

urlpatterns = [
    re_path(r"^(?P<view_id>[0-9]+)/app/$", PageAppView.as_view(), name="app"),
    re_path(
        r"^(?P<view_id>[0-9]+)/app/approve/$",
        PageAppApproveView.as_view(),
        name="approve",
    ),
    re_path(
        r"^(?P<view_id>[0-9]+)/app/withdraw/$",
        PageAppWithdrawView.as_view(),
        name="withdraw",
    ),
    re_path(TABLE + r"list/$", PageAppRowListView.as_view(), name="list_rows"),
    re_path(TABLE + r"$", PageAppRowsView.as_view(), name="rows"),
    re_path(
        TABLE + r"(?P<row_id>[1-9][0-9]{0,17})/$", PageAppRowView.as_view(), name="row"
    ),
]
