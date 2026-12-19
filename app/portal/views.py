import secrets

from desk_views import page
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods
from services import workspace as ws

from . import uploads


def navigation(request: HttpRequest) -> dict:
    """Remember only jobs visible in this run, including links from review."""
    route = getattr(request.resolver_match, "url_name", None)
    selected = request.GET.get("job") if route in {"batch", "queue"} else None
    if selected and ws.store().jobs(selected):
        request.session["portal_job"] = [ws.store().workspace, selected]
    workspace, job = request.session.get("portal_job", (None, None))
    return {"portal_job": job if job and workspace == ws.store().workspace else None}


@never_cache
@require_http_methods(["GET", "POST"])
def upload(request: HttpRequest) -> HttpResponse:
    token = request.session.get("preview", "")
    if not isinstance(token, str) or not token.isascii():
        token = ""
    preview = uploads.lookup(token)
    error = None
    if token and not preview:
        request.session.pop("preview")
        error = "Preview expired or the model changed. Load the CSV again."
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action in {"preview", "sample"}:
                # An invalid replacement must never leave the old file ready to score.
                uploads.discard(token)
                request.session.pop("preview", None)
                preview = None
                request.session["preview"] = uploads.stage(
                    request.FILES.get("file"), action == "sample"
                )
                return redirect("upload")
            submitted = request.POST.get("token")
            if (
                not preview
                or not isinstance(submitted, str)
                or not submitted.isascii()
                or not secrets.compare_digest(submitted, token)
            ):
                raise ValueError(
                    "Preview changed or expired. Check the current file before scoring."
                )
            if action == "discard":
                uploads.discard(token)
                request.session.pop("preview")
                return redirect("upload")
            if action == "score":
                key, created = preview.submit(
                    request.POST.get("manual") == "yes",
                    request.session.get("staff", False),
                )
                return redirect(
                    reverse("batch")
                    + "?job="
                    + key
                    + ("" if created else "&duplicate=1")
                )
            raise ValueError("Select a preview or scoring action.")
        except ValueError as exc:
            error = str(exc)
    return page(request, "upload.html", preview=preview, token=token, error=error)


@never_cache
@require_GET
def exports(request: HttpRequest) -> HttpResponse:
    store = ws.store()
    jobs = store.jobs(kind="Batch")
    workspace, selected = request.session.get("portal_job", (None, None))
    if workspace == store.workspace and selected:
        jobs = store.jobs(selected, kind="Batch") + [
            j for j in jobs if j["id"] != selected
        ]
    return page(request, "exports.html", jobs=jobs)
