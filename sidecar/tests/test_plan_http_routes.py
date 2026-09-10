from fastapi.routing import APIRoute

from inknote_agent.server import app


def _methods(path: str) -> set[str]:
    found: set[str] = set()
    for route in app.routes:
        if isinstance(route, APIRoute) and route.path == path:
            found |= set(route.methods)
    return found


def test_plan_execute_routes_removed() -> None:
    assert "POST" not in _methods("/plans")
    assert "POST" not in _methods("/plans/{plan_id}/run")
    assert "POST" not in _methods("/plans/{plan_id}/steps/{step_id}/run")
    assert "PATCH" not in _methods("/plans/{plan_id}/steps/{step_id}")
    assert "GET" in _methods("/plans/{plan_id}")
    assert "POST" in _methods("/plans/{plan_id}/cancel")
