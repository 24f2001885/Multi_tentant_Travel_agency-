"""
Exhaustive URL-map host-barrier integrity test (Milestone P19).
Verifies every registered route enforces platform vs tenant host boundaries:
  - /platform/* routes 404 on tenant hosts
  - /admin/*, /staff/*, /trekker/*, and tenant API routes 404 on the platform host
"""

import re
import uuid

from werkzeug.exceptions import NotFound


_PARAM_RE = re.compile(r"<(?:(?P<conv>[a-zA-Z_]+):)?(?P<name>[a-zA-Z_][a-zA-Z0-9_]*)>")


def _materialize_rule(rule_str: str) -> str:
    def _repl(match):
        conv = match.group("conv") or "string"
        if conv == "int":
            return "1"
        if conv == "uuid":
            return str(uuid.uuid4())
        return "sample"

    return _PARAM_RE.sub(_repl, rule_str)


def test_every_route_enforces_host_barrier(app, org_a, client_a, client_platform):
    platform_paths = set()
    tenant_paths = set()

    for rule in app.url_map.iter_rules():
        if rule.endpoint == "static":
            continue
        path = _materialize_rule(rule.rule)
        if path.startswith("/platform/"):
            platform_paths.add((path, "GET" in rule.methods))
        elif (
            path.startswith("/admin/")
            or path.startswith("/staff/")
            or path.startswith("/trekker/")
            or path.startswith("/api/v1/")
        ):
            tenant_paths.add((path, "GET" in rule.methods))

    assert len(platform_paths) >= 5
    assert len(tenant_paths) >= 10

    def _probe(client_obj, path: str, supports_get: bool) -> int:
        try:
            resp = client_obj.get(path) if supports_get else client_obj.post(path)
            return resp.status_code
        except NotFound:
            return 404

    for path, supports_get in sorted(platform_paths):
        code = _probe(client_a, path, supports_get)
        assert code == 404, f"Platform route {path} leaked onto tenant host with {code}"

    for path, supports_get in sorted(tenant_paths):
        code = _probe(client_platform, path, supports_get)
        assert code == 404, f"Tenant route {path} leaked onto platform host with {code}"
