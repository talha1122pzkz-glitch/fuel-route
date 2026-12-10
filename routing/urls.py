from django.urls import path

from routing import views

urlpatterns = [
    path("", views.home, name="home"),
    path("api/health/", views.health, name="health"),
    path("api/health", views.health),
    path("api/route/", views.route_api, name="route"),
    path("api/route", views.route_api),
    path("map/<str:map_id>/", views.map_page, name="map"),
]
