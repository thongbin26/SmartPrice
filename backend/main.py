"""SmartPrice API. Without a verified model it says so; it never invents a price."""
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse

from .analytics import MarketFilters, load_market, load_scores, market_summary
from .errors import ApiError, install, log
from .metadata import describe
from .predict import predict as estimate
from .release import ModelState, load_model
from .schemas import PredictRequest

BACKEND = Path(__file__).resolve().parent
ROOT = BACKEND.parent


def create_app(*, release_path=BACKEND / "model_release.json", model_dir=BACKEND / "model",
               metrics_dir=ROOT / "results/metrics", train_dir=None):
    @asynccontextmanager
    async def lifespan(app):
        app.state.model = load_model(release_path, model_dir)
        log.info("model %s", app.state.model.reason or "ready")
        app.state.scores = load_scores(metrics_dir)
        app.state.market = load_market(train_dir or Path(os.environ.get("SMARTPRICE_TRAIN_DIR") or ROOT / "data/splits"))
        yield

    app = FastAPI(title="SmartPrice API", version="0.2.0", lifespan=lifespan)
    app.state.model = ModelState("not_started")
    app.state.scores = app.state.market = None
    install(app)

    @app.get("/health")
    def health(request: Request):
        state = request.app.state.model
        ready = state.reason is None
        return JSONResponse(status_code=200 if ready else 503, content={
            "status": "ok" if ready else "not_ready", "model_loaded": ready,
            "model_version": state.release.model_version if ready else None,
            "stage": state.release.stage if ready else None, "reason": state.reason})

    @app.get("/metadata")
    def metadata(request: Request):
        state = request.app.state.model
        if state.release is None:
            raise ApiError("model_not_ready")
        return describe(state)

    @app.post("/predict")
    def predict(request: Request, payload: PredictRequest):
        state = request.app.state.model
        if state.reason is not None:
            raise ApiError("model_not_ready")
        return estimate(state, payload, request.state.request_id)

    @app.get("/analytics/market")
    def market(request: Request, filters: Annotated[MarketFilters, Query()]):
        if request.app.state.market is None:
            raise ApiError("analytics_unavailable")
        return market_summary(request.app.state.market, filters)

    @app.get("/analytics/models")
    def models(request: Request):
        if request.app.state.scores is None:
            raise ApiError("analytics_unavailable")
        return request.app.state.scores

    return app


app = create_app()
