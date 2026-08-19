from django.urls import path

from apps.returns import views

app_name = "returns-operations"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("new/", views.create_return_view, name="create"),
    path("<uuid:return_id>/", views.return_detail, name="detail"),
    path("<uuid:return_id>/transition/<str:action>/", views.transition_view, name="transition"),
    path("<uuid:return_id>/refund/", views.request_refund_view, name="request-refund"),
    path("outbox/process/", views.process_outbox_view, name="process-outbox"),
]
