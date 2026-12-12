"""Bound complete HTTP bodies before form parsing or application side effects.

The prototype has no streaming-upload endpoints. Bound each payload to six MiB,
enough for the default five-MiB demo PDF plus multipart fields.
This is a per-request bound, not a traffic quota or a complete DoS defense.
"""
from __future__ import annotations

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send


MAX_REQUEST_BODY_BYTES = 6 * 1024 * 1024


class RequestBodyLimitMiddleware:
    def __init__(self, app: ASGIApp, *, max_body_bytes: int = MAX_REQUEST_BODY_BYTES) -> None:
        if type(max_body_bytes) is not int or max_body_bytes < 1:
            raise ValueError("The request-body limit must be a positive integer")
        self.app = app
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def reject(status_code: int) -> None:
            detail = ("Request body exceeds the configured limit."
                      if status_code == 413 else "Malformed request body framing.")
            await JSONResponse({"detail": detail}, status_code=status_code)(scope, receive, send)

        lengths = [value for name, value in scope.get("headers", [])
                   if name.lower() == b"content-length"]
        transfer_encoded = any(name.lower() == b"transfer-encoding"
                               for name, _ in scope.get("headers", []))
        if len(lengths) > 1 or lengths and transfer_encoded:
            await reject(400)
            return
        declared = None
        if lengths:
            value = lengths[0].strip(b" \t")
            if not value or not value.isdigit():
                await reject(400)
                return
            # Compare decimal strings first; never allocate from Content-Length
            # or parse an arbitrarily long integer supplied in a header.
            digits = value.lstrip(b"0") or b"0"
            bound = str(self.max_body_bytes).encode("ascii")
            if len(digits) > len(bound) or len(digits) == len(bound) and digits > bound:
                await reject(413)
                return
            declared = int(digits)

        # Coalesce chunks so an attacker cannot turn many tiny/empty chunks
        # into an unbounded list of retained ASGI-message dictionaries.
        body = bytearray()
        received = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            if message["type"] != "http.request":
                await reject(400)
                return
            chunk = message.get("body", b"")
            received += len(chunk)
            if received > self.max_body_bytes:
                await reject(413)
                return
            body.extend(chunk)
            if not message.get("more_body", False):
                break
        if declared is not None and received != declared:
            await reject(400)
            return

        payload = bytes(body)
        body.clear()
        delivered = False

        async def replay() -> Message:
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": payload, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)
