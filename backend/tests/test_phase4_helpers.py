import threading
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.api.v1 import phase4
from app.api.v1.phase4 import _csv_cell
from app.router.executor import _json_value


def test_csv_cells_neutralize_formula_strings_without_altering_numbers() -> None:
    assert _csv_cell("  =1+1") == "'  =1+1"
    assert _csv_cell("@SUM(A1:A2)") == "'@SUM(A1:A2)"
    assert _csv_cell(-42) == "-42"
    assert _csv_cell(Decimal("-42.25")) == "-42.25"


def test_reconciliation_can_preserve_warehouse_decimal_precision() -> None:
    value = Decimal("12345678901234567890.123456")

    assert _json_value(value, preserve_decimal=True) == "12345678901234567890.123456"


def test_github_provider_does_not_forward_credentials_on_redirect(monkeypatch) -> None:
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            received.append((self.path, self.headers.get("Authorization")))
            self.send_response(302 if self.path == "/redirect" else 200)
            if self.path == "/redirect":
                self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/target")
            self.end_headers()

        def log_message(self, format, *args):
            return None

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    monkeypatch.setattr(phase4, "_GITHUB_API_ORIGIN", f"http://127.0.0.1:{server.server_port}")
    try:
        with pytest.raises(RuntimeError, match="HTTP 302"):
            phase4._github_request("test-token", "GET", "/redirect")
        assert received == [("/redirect", "Bearer test-token")]
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
