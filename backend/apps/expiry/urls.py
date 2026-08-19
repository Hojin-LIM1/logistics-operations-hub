from django.urls import path

from apps.expiry import views

app_name = "expiry"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("upload/", views.upload_samples, name="upload"),
    path("policy/", views.policy, name="policy"),
    path("assessment/<uuid:observation_id>/", views.assessment_detail, name="detail"),
    path("assessment/<uuid:observation_id>/review/", views.review, name="review"),
    path("reference/", views.reference_lookup, name="reference-lookup"),
    path("reference/confirm/", views.reference_confirm, name="reference-confirm"),
    path("reference/manual/", views.reference_manual, name="reference-manual"),
]
