import uuid

from django import forms
from django.conf import settings
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from services.help_cards import CARDS
from services import report_loader as reports
from services import scoring_client as api
from services import workspace as ws


class Transaction(forms.Form):
    Time = forms.FloatField(min_value=0, initial=3600, label="Elapsed time (s)")
    Amount = forms.FloatField(min_value=0, initial=42)
    for i in range(1, 29):
        locals()[f"V{i}"] = forms.FloatField(initial=0)


def context(request):
    data = reports.report("results")
    online, integrity = api.status(ws.version())
    run = settings.REPORTS.parent
    run_id = (
        run.relative_to(settings.ROOT / "runs").as_posix()
        if run.is_relative_to(settings.ROOT / "runs")
        else "reports/"
    )
    return {
        "cards": CARDS,
        "page": request.resolver_match.url_name,
        "data": data,
        "staff": request.session.get("staff"),
        "demo": settings.DEMO,
        "practice": settings.DB_PATH.name == "practice.sqlite3",
        "online": online,
        "integrity": integrity,
        "run": run_id,
        "kind": data.get("data_type", ""),
    }


@never_cache
def overview(request):
    ctx = context(request)
    validation = reports.report("cascade_validation")
    return render(
        request,
        "overview.html",
        {
            **ctx,
            "guide": ws.onboarding(ctx["online"], ctx["integrity"], ctx["staff"]),
            "doctor": ws.readiness(),
            "cascade": validation,
            "suite": reports.report("test_status"),
            "models": reports.benchmarks(ctx["data"], include_curves=False),
        },
    )


@never_cache
def studio(request):
    ctx = context(request)
    ctx["key"] = uuid.uuid4().hex
    form = Transaction(request.POST if request.method == "POST" else None)
    if request.method == "GET" and request.GET.get("sample") == "baseline":
        try:
            form = Transaction(initial=ws.sample_fields())
            ctx["notice"] = (
                "Synthetic sample loaded. Review the fields and select Score transaction."
            )
        except ValueError as exc:
            ctx["error"] = str(exc)
    if request.method == "GET" and "case" in request.GET:
        try:
            case = ws.store().case(int(request.GET["case"]))
            row = case["payload"]
            if len(row.get("V", [])) != 28:
                return redirect("staff_case", cid=case["id"])
        except (ValueError, OverflowError):
            return redirect("score")
        form = Transaction(
            initial={
                "Amount": row["Amount"],
                "Time": row["Time"],
                **{f"V{i}": x for i, x in enumerate(row["V"], 1)},
            }
        )
        ctx.update(cid=case["id"], notice="Saved decision · " + case["when"])
        if case["route"] == "manual":
            ctx.update(
                manual=case["result"],
                error=case["result"].get("reason", "Manual check only."),
            )
        else:
            ctx.update(result=api.Decision(**case["result"]), effects=case["effects"])
    if form.is_valid():
        fields = form.cleaned_data
        row = {
            "Time": fields["Time"],
            "Amount": fields["Amount"],
            "V": [fields[f"V{i}"] for i in range(1, 29)],
        }
        token = request.POST.get("key")
        ctx.update(
            ws.score_single(
                row,
                token,
                staff=ctx["staff"],
                online=ctx["online"],
                issue=ctx["integrity"],
            )
        )
        if token and ctx.get("cid"):
            return redirect(f"/score/?case={ctx['cid']}#decision")
    ctx.update(ws.effect_context(ctx.get("effects")))
    return render(
        request, "score.html", {**ctx, "form": form, "features": list(form)[2:]}
    )


def benchmarks(request):
    ctx = context(request)
    return render(
        request, "benchmarks.html", {**ctx, "charts": reports.benchmarks(ctx["data"])}
    )


def diagnostics(request):
    ctx = context(request)
    return render(
        request,
        "diagnostics.html",
        {
            **ctx,
            "selection": reports.report("quantum_selection"),
            "stats": reports.report("circuit_stats"),
            "logs": reports.logs(),
            "variance": reports.report("pca_variance").get("explained_variance_ratio"),
            "matrix": reports.report("kernel_matrix").get("matrix"),
            "circuit": reports.read(
                settings.REPORTS / "figures/circuit_zz_default.txt"
            ),
        },
    )
