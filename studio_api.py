"""Studio HTTP adapter for a single operator-selected frozen run."""

import json
import os
import sqlite3
import secrets
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException

from desk.engines import Simulator
from desk.store import ExplanationCache
from src.serve import explanations
from src.local_config import require_single_worker, load_env, selected_run, workspace_db
from src.serve.schemas import Transaction
from src.serve.metrics import version_info
from src.serve.runtime import configured_runs, initialize, install, report

load_env()


def build_registry():
    root = Path(__file__).resolve().parent / "runs"
    if os.getenv("DESK_DEMO") != "1":
        configured_runs(root)
    selected = selected_run()
    if selected is None:
        return None
    from src.serve.registry import ModelRegistry

    registry = ModelRegistry(root, {"default": selected.relative_to(root).as_posix()})
    try:
        registry.get("default")
    except Exception:
        registry.close()
        raise
    return registry


@asynccontextmanager
async def lifespan(app):
    require_single_worker()
    if len(os.environ.get("STUDIO_API_KEY", "")) < 32:
        raise RuntimeError("Set STUDIO_API_KEY to at least 32 characters")
    initialize(app, {"studio": os.environ["STUDIO_API_KEY"]}, build_registry)
    try:
        app.state.explanation_cache = ExplanationCache(workspace_db())
    except (OSError, sqlite3.Error) as exc:
        report("explanation_cache_unavailable", exc)
        app.state.explanation_cache = None
    try:
        yield
    finally:
        app.state.models.replace(None)


app = FastAPI(lifespan=lifespan)
install(app)


def verified(x_api_key: str = Header(default="")):
    if not secrets.compare_digest(
        x_api_key.encode(), app.state.keys["studio"].encode()
    ):
        raise HTTPException(401)
    with app.state.models.borrow() as registry:
        try:
            model = registry.get("default") if registry else Simulator()
        except Exception as exc:
            report("model_unavailable", exc)
            raise HTTPException(503, "Frozen model unavailable") from None
        yield model


VerifiedModel = Annotated[object, Depends(verified)]


@app.get("/health")
def health():
    return {"status": "ok", "instance": os.getenv("DESK_INSTANCE", "")}


@app.get("/version")
def version(model: VerifiedModel):
    return version_info(model.version)


@app.get("/metadata")
def metadata(model: VerifiedModel):
    return {"model_version": model.version}


@app.post("/score")
def score(transaction: Transaction, model: VerifiedModel):
    try:
        result, _ = model.score(transaction, mode="quantum", include_stage1=True)
        route = result["stage_used"]
        app.state.metrics.scored("quantum", route)
        cfg = model.settings
        band = cfg["quantum_cascade"]
        thresholds = (
            cfg["stage1_thresholds"] if "fallback" in route else band["thresholds"]
        )
        return {
            **result,
            "low": band["low"],
            "high": band["high"],
            "threshold": thresholds[cfg["deployment_threshold_strategy"]],
        }
    except Exception as exc:
        report("inference_failed", exc)
        raise HTTPException(503, "Inference unavailable") from None


# Bound optional explanation work independently of the scoring path.
_explanation_slots = threading.BoundedSemaphore(2)


@app.post("/explain")
def attribution(transaction: Transaction, model: VerifiedModel):
    cache = app.state.explanation_cache
    digest = explanations.transaction_hash(transaction)
    if cache is not None:
        try:
            row = cache.get(model.version, digest)
            if row is not None:
                base, encoded = row
                effects = explanations.validated_effects(json.loads(encoded))
                if effects and isinstance(base, float) and 0 <= base <= 1:
                    return explanations.response(model.version, base, effects)
        except (sqlite3.Error, ValueError, TypeError, RecursionError) as exc:
            report("explanation_cache_read_failed", exc)

    if not _explanation_slots.acquire(blocking=False):
        raise HTTPException(429, "Explanation capacity reached")
    try:
        result = explanations.attribution(model, transaction)
    except TimeoutError:
        raise HTTPException(504, "Explanation timed out") from None
    except Exception as exc:
        report("explanation_failed", exc)
        raise HTTPException(503, "Explanation unavailable") from None
    finally:
        _explanation_slots.release()

    if cache is not None:
        try:
            cache.put(model.version, digest, result)
        except (sqlite3.Error, ValueError) as exc:
            report("explanation_cache_write_failed", exc)
    return result
