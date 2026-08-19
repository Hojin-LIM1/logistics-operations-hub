from django.contrib import admin

from apps.expiry.models import (
    ExpiryAssessment,
    ExpiryObservation,
    ExpiryPolicy,
    ShelfLifeReference,
)

admin.site.register(ExpiryPolicy)
admin.site.register(ShelfLifeReference)
admin.site.register(ExpiryObservation)
admin.site.register(ExpiryAssessment)
