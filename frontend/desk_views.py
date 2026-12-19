import csv
import uuid

from django import forms
from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from services import scoring_client as api
from services import workspace as ws
from views import context

from desk import manual
from desk.store import ACTIONS


def sample_csv(request):
    return HttpResponse(
        ws.sample_csv(),
        content_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=synthetic-sample.csv"},
    )


def ready(request):
    return JsonResponse({"instance": settings.INSTANCE})


@require_POST
def mode(request):
    request.session["staff"] = request.POST.get("staff") == "yes"
    return redirect("bank" if request.session["staff"] else "overview")


def page(request, template, **kwargs):
    return render(
        request, template, {**context(request), "key": uuid.uuid4().hex, **kwargs}
    )


@never_cache
def batch(request):
    error = None
    manual_only = request.GET.get("manual") == "yes"
    if request.method == "POST":
        try:
            key, new = ws.submit(
                request.POST,
                request.FILES.get("file"),
                manual_only or request.session.get("staff"),
            )
            return redirect("/batch/?job=" + key + ("" if new else "&duplicate=1"))
        except (ValueError, OSError) as exc:
            error = (
                str(exc)
                if isinstance(exc, ValueError)
                else "Place creditcard.csv in data/raw and retry."
            )
    items = ws.store().jobs()
    selected = (
        ws.store().jobs(request.GET.get("job")) if request.GET.get("job") else items
    )
    return page(
        request,
        "batch.html",
        jobs=items,
        manual_only=manual_only,
        current=next(iter(selected), None),
        duplicate=request.GET.get("duplicate"),
        error=error
        or (
            "Job unavailable in this run."
            if request.GET.get("job") and not selected
            else None
        ),
    )


def job_summary(item: dict) -> dict:
    # Leave assessment evidence and transaction data out of the polling feed.
    info = item["info"]
    return {**item, "info": {k: info[k] for k in ("error", "routes") if k in info}}


@never_cache
def progress(request, key=None):
    store = ws.store()
    jobs = [job_summary(item) for item in store.jobs(key)]
    if key is None:
        selected = request.GET.get("job")
        if selected and not any(job["id"] == selected for job in jobs):
            jobs.extend(job_summary(item) for item in store.jobs(selected))
        return JsonResponse({"jobs": jobs})

    return JsonResponse(
        jobs[0] if jobs else {"error": "Job not found"}, status=200 if jobs else 404
    )


def dataset(request):
    last = next(iter(ws.store().jobs(kind="ULB preflight")), None)
    return page(
        request,
        "dataset.html",
        last=last,
        info=last["info"] if last else {},
        doctor=ws.readiness(),
    )


def action(request, staff=False, cid=None):
    data = request.POST
    return ws.store().review(
        [cid] if cid else data.getlist("ids"),
        data.get("action"),
        data.get("actor", ""),
        data.get("note", ""),
        data.get("key", ""),
        data.get("assignee", ""),
        staff,
        data.getlist("checks"),
    )


class ProbabilityRange(forms.Form):
    min_score = forms.FloatField(required=False, min_value=0, max_value=1)
    max_score = forms.FloatField(required=False, min_value=0, max_value=1)

    def clean(self):
        values = super().clean()
        low, high = values.get("min_score"), values.get("max_score")
        if low is not None and high is not None and low > high:
            raise forms.ValidationError("Minimum exceeds maximum.")
        return values


RANGE_ERROR = (
    "Use probabilities from 0 to 1, with the minimum no higher than the maximum."
)


@never_cache
def queue(request):
    error = notice = None
    bounds = ProbabilityRange(request.GET)
    if request.method == "POST" and bounds.is_valid():
        if request.session.get("staff"):
            return redirect("bank")
        try:
            notice = (
                "Review saved."
                if action(request)
                else "Duplicate ignored. Already saved."
            )
        except ValueError as exc:
            error = str(exc)
    store = ws.store()
    filters = request.GET.copy()
    raw = filters.pop("offset", ["0"])[-1]
    offset = min(int(raw), 10000000) if len(raw) <= 10 and raw.isdecimal() else 0
    if bounds.is_valid():
        rows = store.queue({**filters.dict(), **bounds.cleaned_data}, 101, offset)
    else:
        error = RANGE_ERROR
        rows = []
    return page(
        request,
        "queue.html",
        cases=rows[:100],
        filters=filters,
        query=filters.urlencode(),
        previous=max(0, offset - 100),
        offset=offset,
        more=offset + 100 if len(rows) > 100 else None,
        metrics=store.metrics(),
        actions=ACTIONS,
        notice=notice,
        error=error,
    )


def export(request):
    bounds = ProbabilityRange(request.GET)
    if not bounds.is_valid():
        return HttpResponse(RANGE_ERROR, content_type="text/plain", status=400)
    response = HttpResponse(
        content_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="cases.csv"'},
    )
    writer = csv.writer(response)
    fields = [
        "id",
        "source",
        "job",
        "pos",
        "when",
        "updated_when",
        "score",
        "band",
        "route",
        "status",
        "assignee",
        "mode",
    ]
    writer.writerow(["workspace", "model_version", *fields])
    store = ws.store()
    for case in store.queue({**request.GET.dict(), **bounds.cleaned_data}, -1):
        values = [str(case[k]) if case[k] is not None else "" for k in fields]
        writer.writerow(
            [
                store.workspace,
                case["result"].get("model_version", "manual"),
                *[
                    ("'" + s if s.lstrip().startswith(("=", "+", "-", "@")) else s)
                    for s in values
                ],
            ]
        )
    return response


@never_cache
def inspect(request, cid, staff=False):
    if request.session.get("staff") and not staff:
        return redirect("staff_case", cid=cid)
    store = ws.store()
    error = notice = None
    try:
        case = store.case(cid)
    except ValueError:
        return redirect("queue")
    if request.method == "POST":
        try:
            if request.POST.get("action") == "rescore" and not staff:
                notice = (
                    "Automated score saved. Earlier checks remain in history."
                    if ws.handoff(case, request.POST)
                    else "Duplicate ignored. Already rescored."
                )
            else:
                notice = (
                    "Saved to analyst queue."
                    if action(request, staff, cid)
                    else "Duplicate ignored."
                )
            case = store.case(cid)
        except (ValueError, api.ServiceError) as exc:
            error = str(exc)
    return page(
        request,
        "case.html",
        case=case,
        request_query=request.GET.urlencode(),
        **ws.effect_context([] if staff else ws.effects_for(case)),
        bank=staff,
        manual=manual.check(case["payload"]),
        actions=ACTIONS,
        error=error,
        notice=notice,
    )


class ManualForm(forms.Form):
    Amount = forms.FloatField(required=False, min_value=0)
    Time = forms.FloatField(
        required=False, min_value=0, label="Elapsed seconds if known"
    )
    pattern = forms.BooleanField(
        required=False, label="Unusual timing or activity reported"
    )


@never_cache
def bank(request):
    form = ManualForm(request.POST if request.method == "POST" else None)
    if form.is_valid():
        row = form.cleaned_data
        cid = ws.store().create(
            row,
            manual.check(row),
            "Staff entry · unverified",
            "manual_fallback",
            submission=ws.submission("bank", request.POST.get("key"), row),
        )
        return redirect("staff_case", cid=cid)
    return page(
        request,
        "bank.html",
        form=form,
        cases=ws.store().queue(
            {"status": "open", "sort": "urgent"}, 20, pending_staff=True
        ),
    )
