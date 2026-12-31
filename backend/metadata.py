"""Form description: what TRAIN covers comes from the release, what is allowed comes from the schema."""
from smartprice.config import MODEL_INPUT

from .schemas import MIN_BUSINESS_FEATURES, PredictRequest

UNITS = {"ram_gb": "GB", "storage_gb": "GB", "screen_size": "inch", "resolution_width": "px",
         "resolution_height": "px", "refresh_rate": "Hz", "rear_camera_mp": "MP", "front_camera_mp": "MP",
         "battery_mah": "mAh", "charging_watt": "W"}


def limit(info, kind):
    return next((getattr(rule, kind) for rule in info.metadata if hasattr(rule, kind)), None)


def describe_field(name, domain):
    info = PredictRequest.model_fields[name]
    field = {"type": domain.type, "required": info.is_required()}
    if domain.type == "number":
        field["unit"] = UNITS.get(name)
    field |= domain.model_dump(exclude={"type", "rare_values"})
    if domain.type == "number":
        field |= {"min_allowed": limit(info, "ge"), "max_allowed": limit(info, "le")}
    return field


def describe(state):
    release = state.release
    dates = release.domain["collected_at"]
    return {
        "model": {"ready": state.reason is None, "model_version": release.model_version,
                  "stage": release.stage, "estimator": release.estimator},
        "data": {"dataset_version": release.training.dataset_version, "partition": release.training.partition,
                 "date_from": dates.train_min, "date_to": dates.train_max},
        "fields": {name: describe_field(name, release.domain[name]) for name in MODEL_INPUT},
        "min_business_features": MIN_BUSINESS_FEATURES,
        "explanation_groups": release.explanation_groups,
    }
