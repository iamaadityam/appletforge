"""Container health probe: ``python -m appletforge.healthcheck``.

Used by the Dockerfile HEALTHCHECK. Exit code 0 = healthy, 1 = unhealthy.
Kubernetes uses the HTTP endpoints directly (see k8s/deployment.yaml).
"""

from __future__ import annotations

import os
import sys
import urllib.request


def check(url: str, timeout: float = 3.0) -> bool:
    try:
        # only ever called with the fixed http://127.0.0.1 URL from main()
        with urllib.request.urlopen(url, timeout=timeout) as resp:  # noqa: S310  # nosec B310
            return 200 <= resp.status < 300
    except OSError:
        return False


def main() -> int:
    port = os.environ.get("STREAMLIT_SERVER_PORT", "8501")
    ok = check(f"http://127.0.0.1:{port}/_stcore/health")
    print("healthy" if ok else "unhealthy")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
