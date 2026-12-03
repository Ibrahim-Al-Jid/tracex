"""The reverse proxy must accept what the application accepts (ADR-016 ``zip_max_compressed_bytes``).

nginx's default ``client_max_body_size`` is 1 MB, so with no directive every upload between 1 MB and the
application's 50 MiB limit was rejected by the proxy with nginx's own HTML 413 before the API could
answer it. The docker job in CI only exercises health, register and login, so it never sees this; reading
both files here makes the two values fail together instead of drifting apart silently.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
LIMITS = REPO_ROOT / "configs" / "limits.json"
NGINX = REPO_ROOT / "apps" / "web" / "nginx.conf"

_SUFFIX = {"": 1, "k": 1024, "m": 1024**2, "g": 1024**3}


def nginx_size(value: str) -> int:
    """nginx sizes are a number with an optional k/m/g suffix, all powers of 1024."""
    match = re.fullmatch(r"(\d+)([kKmMgG]?)", value.strip())
    assert match, f"unreadable nginx size: {value!r}"
    return int(match.group(1)) * _SUFFIX[match.group(2).lower()]


def client_max_body_size(conf: str) -> int | None:
    match = re.search(r"^\s*client_max_body_size\s+([^;]+);", conf, re.MULTILINE)
    return nginx_size(match.group(1)) if match else None


def test_the_proxy_accepts_the_application_upload_limit() -> None:
    limit = json.loads(LIMITS.read_text())["zip_max_compressed_bytes"]
    configured = client_max_body_size(NGINX.read_text())
    assert configured is not None, (
        "apps/web/nginx.conf sets no client_max_body_size, so nginx keeps its 1 MB default and rejects "
        f"every upload over 1 MB, including one under the application's {limit}-byte limit"
    )
    assert configured == limit, (
        f"nginx accepts {configured} bytes and the application's zip limit is {limit} bytes; a body between "
        "the two is rejected by the proxy instead of being answered by the API"
    )
