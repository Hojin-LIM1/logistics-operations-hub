from django.urls import path

from apps.inventory import views

app_name = "inventory"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("lookup/", views.lookup, name="lookup"),
    path("ledger/", views.ledger, name="ledger"),
    path("pms/import/", views.pms_import, name="pms-import"),
    path("inbound/import/", views.inbound_import, name="inbound-import"),
    path("movement/new/", views.manual_movement, name="manual-movement"),
    path("movement/<uuid:movement_id>/reverse/", views.reverse_movement_view, name="reverse"),
    path("returns/<uuid:return_id>/restock/", views.return_restock, name="return-restock"),
]
