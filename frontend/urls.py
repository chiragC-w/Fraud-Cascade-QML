import desk_views as desk
import views
from django.urls import path

urlpatterns = [
    path("ready/", desk.ready),
    path("mode/", desk.mode, name="mode"),
    path("batch/sample.csv", desk.sample_csv, name="sample_csv"),
    path("batch/", desk.batch, name="batch"),
    path("progress/", desk.progress, name="progress"),
    path("progress/<str:key>/", desk.progress),
    path("dataset/", desk.dataset, name="dataset"),
    path("queue/", desk.queue, name="queue"),
    path("queue/export/", desk.export, name="export"),
    path("queue/<int:cid>/", desk.inspect, name="case"),
    path("bank/", desk.bank, name="bank"),
    path("bank/<int:cid>/", desk.inspect, {"staff": True}, name="staff_case"),
    path("", views.overview, name="overview"),
    path("score/", views.studio, name="score"),
    path("benchmarks/", views.benchmarks, name="benchmarks"),
    path("diagnostics/", views.diagnostics, name="diagnostics"),
]
