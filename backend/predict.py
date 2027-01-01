"""One price for one configuration, with what the caller should know about it."""
import math

from smartprice.preprocessing import clean_category

from smartprice.config import FEATURES
from .schemas import MIN_BUSINESS_FEATURES
from .errors import ApiError, log
from .metadata import UNITS
from .release import model_frame


def number(value, unit=None):
    return f"{value:g}".replace(".", ",") + (f" {unit}" if unit else "")


def warn(code, field, message):
    return {"code": code, "field": field, "message": message}


def spellings(values):
    """The spellings the preprocessor compares; values it treats as missing are left out."""
    if not values:
        return set()
    return {v for v in clean_category([[value] for value in values])[:, 0] if isinstance(v, str)}


def range_warning(name, value, domain):
    if domain.train_min <= value <= domain.train_max:
        return None
    if domain.type == "date":
        shown, low, high = (f"{d:%d/%m/%Y}" for d in (value, domain.train_min, domain.train_max))
    else:
        unit = UNITS.get(name)
        shown, low, high = number(value, unit), number(domain.train_min), number(domain.train_max, unit)
    return warn("out_of_range", name, f"{shown} nằm ngoài miền đã học, từ {low} đến {high}.")


def category_warning(name, value, domain):
    asked = spellings([value])
    if asked <= spellings([option.value for option in domain.options]):  # Also true when nothing was asked.
        return None
    if asked <= spellings(domain.rare_values):
        return warn("rare_category", name, "Giá trị này có quá ít trong dữ liệu huấn luyện, "
                                           "nên mô hình không học riêng cho nó.")
    return warn("unseen_category", name, "Giá trị này chưa có trong dữ liệu huấn luyện.")


def binary_warning(name, value, domain):
    if value in domain.train_values:
        return None
    return warn("unseen_value", name, "Dữ liệu huấn luyện chưa có lựa chọn này, nên nó không được phản ánh vào giá.")


CHECKS = {"category": category_warning, "number": range_warning, "date": range_warning, "binary": binary_warning}


def domain_warnings(payload, release):
    found = (CHECKS[domain.type](name, value, domain) for name, domain in release.domain.items()
             if (value := getattr(payload, name)) is not None)
    return [warning for warning in found if warning]


def price(pipeline, frame, request_id):
    try:
        value = float(pipeline.predict(frame)[0])
    except Exception as exc:
        log.error("%s inference failed with %s", request_id, type(exc).__name__)
        raise ApiError("inference_error") from None
    if not math.isfinite(value) or round(value) <= 0:
        raise ApiError("invalid_prediction")
    return round(value)


def explain(explainer, frame, prediction, request_id):
    if explainer is None:
        return None
    try:
        return explainer.explain(frame, prediction)
    except Exception as exc:  # The price is still valid without it.
        log.error("%s explanation failed with %s", request_id, type(exc).__name__)
        return None


def predict(state, payload, request_id):
    release, frame = state.release, model_frame(payload)
    prediction = price(state.pipeline, frame, request_id)
    warnings = domain_warnings(payload, release)
    if release.estimator == "ridge_selected_log":
        if sum(getattr(payload, key) not in (None, "") for key in FEATURES) <= MIN_BUSINESS_FEATURES:
            warnings.append(warn("minimal_input", None, "Bạn mới nhập số thông số tối thiểu. "
                                 "Hãy bổ sung thông số để giảm nguy cơ sai lệch lớn."))
        if release.training.max_price_vnd and prediction > release.training.max_price_vnd:
            warnings.append(warn("above_train_max", None, "Giá dự đoán vượt mức cao nhất trong dữ liệu huấn luyện."))
    explanation = explain(state.explainer, frame, prediction, request_id)
    if explanation is None:
        warnings.append(warn("explanation_unavailable", None, "Chưa giải thích được mức giá này."))
    return {"prediction_vnd": prediction, "prediction_interval": release.interval, "warnings": warnings,
            "explanation": explanation, "model_version": release.model_version, "stage": release.stage,
            "data_as_of": release.data_as_of}
