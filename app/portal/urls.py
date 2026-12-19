from django.urls import path

from frontend.urls import urlpatterns as studio_routes

from . import views

urlpatterns = [
    path("upload/", views.upload, name="upload"),
    path("export/", views.exports, name="exports"),
    *studio_routes,
]
