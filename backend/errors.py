"""One error shape for the whole API, plus the request log.

Neither the response nor the log repeats what the client sent.
"""
import logging
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

log = logging.getLogger("smartprice.api")

ERRORS = {
    "validation_error": (422, "Dữ liệu nhập chưa hợp lệ."),
    "model_not_ready": (503, "Mô hình chưa sẵn sàng."),
    "analytics_unavailable": (503, "Chưa đọc được dữ liệu phân tích."),
    "not_found": (404, "Không có địa chỉ này."),
    "method_not_allowed": (405, "Địa chỉ này không nhận phương thức vừa gọi."),
    "invalid_prediction": (500, "Mô hình cho ra giá không hợp lệ với cấu hình này."),
    "inference_error": (500, "Không tính được giá cho cấu hình này."),
    "internal_error": (500, "Máy chủ gặp lỗi khi xử lý yêu cầu."),
}
HTTP_CODES = {404: "not_found", 405: "method_not_allowed"}

FIELD_MESSAGES = {
    "numeric_boolean": "Hãy nhập số, không dùng true/false.",
    "missing": "Bắt buộc nhập.",
    "extra_forbidden": "Trường này không được hỗ trợ.",
    "greater_than": "Phải lớn hơn {gt:g}.",
    "greater_than_equal": "Không được nhỏ hơn {ge:g}.",
    "less_than_equal": "Không được lớn hơn {le:g}.",
    "finite_number": "Phải là số hữu hạn.",
    "literal_error": "Chỉ nhận các giá trị: {expected}.",
    "string_too_short": "Không được để trống.",
    "json_invalid": "Nội dung gửi lên không phải JSON hợp lệ.",
    "too_few_features": "Cần ít nhất 5 thông số có giá trị.",
    "release_year_after_collected_at": "Năm ra mắt không được sau năm của ngày tham chiếu.",
}
TYPE_MESSAGES = {"float": "Phải là số.", "int": "Phải là số nguyên.", "date": "Phải là ngày dạng YYYY-MM-DD.",
                 "string": "Phải là chuỗi ký tự."}


class ApiError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def error_response(request, code, *, fields=None, headers=None):
    status, message = ERRORS[code]
    error = {"code": code, "message": message}
    if fields is not None:
        error["fields"] = fields
    error["request_id"] = request.state.request_id
    return JSONResponse({"error": error}, status_code=status, headers=headers)


def describe(error):
    kind, loc = error["type"], error["loc"]
    field = loc[1] if len(loc) > 1 and isinstance(loc[1], str) else None
    template = FIELD_MESSAGES.get(kind) or TYPE_MESSAGES.get(kind.split("_")[0], "Giá trị không hợp lệ.")
    return {"field": field, "code": kind, "message": template.format(**error.get("ctx", {}))}


def install(app: FastAPI):
    # uvicorn configures only its own loggers, so without a handler these lines would be lost.
    log.setLevel(logging.INFO)
    if not log.handlers:
        log.addHandler(logging.StreamHandler())

    @app.middleware("http")
    async def track(request: Request, call_next):
        request.state.request_id = uuid4().hex[:8]
        start = perf_counter()
        try:
            response = await call_next(request)
        except Exception as exc:
            # The type is enough to start looking; the message may contain input values.
            log.error("%s failed with %s", request.state.request_id, type(exc).__name__)
            response = error_response(request, "internal_error")
        response.headers["x-request-id"] = request.state.request_id
        log.info("%s %r %d %.0f ms", request.state.request_id, request.url.path, response.status_code,
                 1000 * (perf_counter() - start))
        return response

    @app.exception_handler(ApiError)
    async def api_error(request, exc):
        return error_response(request, exc.code)

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request, exc):
        return error_response(request, "validation_error", fields=[describe(e) for e in exc.errors()])

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        if exc.status_code == 400:  # FastAPI could not decode the body at all.
            fields = [{"field": None, "code": "json_invalid", "message": FIELD_MESSAGES["json_invalid"]}]
            return error_response(request, "validation_error", fields=fields)
        return error_response(request, HTTP_CODES.get(exc.status_code, "internal_error"), headers=exc.headers)
