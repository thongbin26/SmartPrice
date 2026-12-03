"""Starter only; no model loaded and no invented predictions."""
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from .schemas import PredictRequest

app = FastAPI(title="SmartPrice API", version="0.1.0")
MODEL_PATH = Path(__file__).resolve().parent / "model" / "best_model.joblib"

@app.get("/health")
def health():
    # TV1 TODO: replace after implementing trusted model loading + readiness check.
    return JSONResponse(status_code=503, content={"status": "not_ready", "model_loaded": False, "artifact_exists": MODEL_PATH.is_file()})

@app.post("/predict")
def predict(payload: PredictRequest):
    # TV1 TODO: apply fitted pipeline, interval and SHAP. No dummy price.
    raise HTTPException(status_code=503, detail="Model inference not implemented in starter kit")
