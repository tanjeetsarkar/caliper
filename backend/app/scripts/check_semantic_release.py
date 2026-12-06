import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> None:
        return None


def main() -> int:
    origin = os.environ.get("CALIPER_GOVERNANCE_URL", "")
    token = os.environ.get("CALIPER_GOVERNANCE_TOKEN", "")
    event_path = os.environ.get("GITHUB_EVENT_PATH", "")
    parsed = urllib.parse.urlparse(origin)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
        or not token
        or not event_path
    ):
        print("Semantic governance URL, token, or GitHub event is not configured.", file=sys.stderr)
        return 1
    try:
        with open(event_path, encoding="utf-8") as event_file:
            event = json.load(event_file)
        payload = {
            "repository": event["repository"]["full_name"],
            "pull_number": event["pull_request"]["number"],
            "head_sha": event["pull_request"]["head"]["sha"],
        }
        request = urllib.request.Request(
            f"{origin.rstrip('/')}/api/v1/github/check-release",
            data=json.dumps(payload).encode(),
            headers={
                "Content-Type": "application/json",
                "X-Caliper-Governance-Token": token,
            },
            method="POST",
        )
        opener = urllib.request.build_opener(_NoRedirect())
        with opener.open(request, timeout=30) as response:
            result = json.load(response)
        if result.get("status") not in {"verified", "not_applicable"}:
            raise ValueError("unexpected governance response")
    except (OSError, KeyError, TypeError, ValueError, urllib.error.URLError) as exc:
        print(f"Semantic governance check failed ({type(exc).__name__}).", file=sys.stderr)
        return 1
    print(f"Semantic governance: {result['status']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
