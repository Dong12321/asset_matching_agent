from fastapi import Request
from fastapi.responses import JSONResponse
from typing import Any


def success_response(data: Any = None, message: str = "ok") -> dict:
    return {"code": 200, "message": message, "data": data}


def error_response(message: str, code: int = 400) -> dict:
    return {"code": code, "message": message, "data": None}
