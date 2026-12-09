"""명세 공통 에러 형식 {"error": {"code", "message", ...}} (docs/api-contracts.md 공통 규칙)."""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, **extra):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message
        self.extra = extra  # 에러 본문에 더 넣을 필드 (예: existing_todo_id)


def invalid(message: str) -> ApiError:
    return ApiError(400, "INVALID_REQUEST", message)


def bad(code: str, message: str) -> ApiError:
    return ApiError(400, code, message)


def user_not_found() -> ApiError:
    return ApiError(404, "USER_NOT_FOUND", "사용자를 찾을 수 없습니다")


def error_body(code: str, message: str, **extra) -> dict:
    return {"error": {"code": code, "message": message, **extra}}


def install(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(_: Request, e: ApiError):
        return JSONResponse(error_body(e.code, e.message, **e.extra), status_code=e.status)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, e: RequestValidationError):
        # FastAPI 기본은 422지만 명세는 형식 오류를 400 INVALID_REQUEST로 정함
        first = e.errors()[0] if e.errors() else {}
        where = ".".join(str(p) for p in first.get("loc", ()) if p not in ("body", "query", "path"))
        message = f"{where}: {first.get('msg', '형식 오류')}" if where else "요청 형식이 맞지 않습니다"
        return JSONResponse(error_body("INVALID_REQUEST", message), status_code=400)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, e: StarletteHTTPException):
        headers = getattr(e, "headers", None)  # 405의 Allow 등 Starlette가 붙인 헤더는 그대로
        if e.status_code == 404:
            return JSONResponse(error_body("ROUTE_NOT_FOUND", "없는 경로입니다"), status_code=404, headers=headers)
        if e.status_code == 405:
            return JSONResponse(error_body("METHOD_NOT_ALLOWED", "허용하지 않는 메서드입니다"), status_code=405,
                                headers=headers)
        return JSONResponse(error_body("HTTP_ERROR", str(e.detail)), status_code=e.status_code, headers=headers)
