from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class SpreadsheetRefreshCors:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] != "/api/v1/spreadsheets/refresh":
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get("headers", []))
        origin = headers.get(b"origin")
        if not origin:
            await self.app(scope, receive, send)
            return
        if scope["method"] == "OPTIONS" and b"access-control-request-method" in headers:
            requested = {
                header.strip().lower()
                for header in headers.get(b"access-control-request-headers", b"").split(b",")
                if header.strip()
            }
            valid = (
                headers[b"access-control-request-method"].upper() == b"POST"
                and requested.issubset({b"content-type"})
            )
            response = PlainTextResponse(
                "OK" if valid else "CORS request is not allowed",
                status_code=200 if valid else 400,
                headers={
                    "Access-Control-Allow-Origin": "*",
                    "Access-Control-Allow-Methods": "POST",
                    "Access-Control-Allow-Headers": "Content-Type",
                    "Cache-Control": "no-store",
                },
            )
            await response(scope, receive, send)
            return
        if scope["method"] != "POST":
            await self.app(scope, receive, send)
            return

        async def send_with_cors(message: Message) -> None:
            if message["type"] == "http.response.start":
                response_headers = [
                    (name, value)
                    for name, value in message.get("headers", [])
                    if name.lower() not in {b"access-control-allow-origin", b"cache-control"}
                ]
                response_headers.extend(
                    [(b"access-control-allow-origin", b"*"), (b"cache-control", b"no-store")]
                )
                message["headers"] = response_headers
            await send(message)

        await self.app(scope, receive, send_with_cors)
