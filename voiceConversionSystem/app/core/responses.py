from typing import Any


def success(data: Any, *, meta: dict[str, Any] | None = None) -> dict[str, Any]:
    result: dict[str, Any] = {"data": data}
    if meta is not None:
        result["meta"] = meta
    return result


def error(code: str, message: str, *, data: Any = None) -> dict[str, Any]:
    result: dict[str, Any] = {"error": {"code": code, "message": message}}
    if data is not None:
        result["error"]["data"] = data
    return result
