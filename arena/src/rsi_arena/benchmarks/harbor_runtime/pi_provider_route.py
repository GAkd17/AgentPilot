"""Forward one Pi trial's chat requests over a private Unix socket."""

from __future__ import annotations

import json
import os
import secrets
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit


@dataclass(frozen=True)
class PiRoute:
    socket_name: str
    bearer: str
    chat_path: str


@asynccontextmanager
async def open_pi_route(
    logs_dir: Path, *, api_base: str, model_id: str, credential: str
):
    """Keep the provider key on the host and expose only the frozen model."""
    # Loading Arena or replaying frozen news does not require the solver extra.
    from aiohttp import ClientError, ClientSession, ClientTimeout, DummyCookieJar, web

    base = urlsplit(api_base)
    if (
        base.scheme not in {"http", "https"}
        or not base.hostname
        or base.username is not None
        or base.query
        or base.fragment
    ):
        raise ValueError("Expected a provider base URL without credentials or query")
    route = PiRoute(
        socket_name="pi-" + secrets.token_hex(8) + ".sock",
        bearer=secrets.token_urlsafe(32),
        chat_path=f"/{base.netloc}{base.path.rstrip('/')}/chat/completions",
    )
    upstream_url = api_base.rstrip("/") + "/chat/completions"
    # The trial timeout includes the entire streaming response.
    async with ClientSession(
        timeout=ClientTimeout(total=None), cookie_jar=DummyCookieJar()
    ) as client:

        async def completions(request):
            if request.headers.get("Authorization") != "Bearer " + route.bearer:
                raise web.HTTPUnauthorized()
            body = await request.read()
            try:
                payload = json.loads(body)
            except ValueError:
                raise web.HTTPBadRequest(text="Invalid chat completion payload")
            if not isinstance(payload, dict) or payload.get("model") != model_id:
                raise web.HTTPBadRequest(text="Model differs from the frozen route")

            # Never forward candidate-supplied routing, cookie or auth headers.
            headers = {
                "Authorization": "Bearer " + credential,
                "Content-Type": "application/json",
                "Accept": request.headers.get("Accept", "*/*"),
            }
            try:
                upstream = await client.post(
                    upstream_url, data=body, headers=headers, allow_redirects=False
                )
            except ClientError:
                raise web.HTTPBadGateway(text="Pi provider connection failed")
            async with upstream:
                response_headers = {
                    k: v
                    for k, v in upstream.headers.items()
                    if k.lower() in {"content-type", "retry-after"}
                }
                if not 200 <= upstream.status < 300:
                    # A provider error can include identifying account details.
                    return web.json_response(
                        {"error": {"message": f"Provider returned {upstream.status}"}},
                        status=upstream.status,
                        headers={"Retry-After": upstream.headers["Retry-After"]}
                        if "Retry-After" in upstream.headers
                        else None,
                    )
                response = web.StreamResponse(
                    status=upstream.status, headers=response_headers
                )
                await response.prepare(request)
                async for chunk in upstream.content.iter_any():
                    await response.write(chunk)
                return response

        app = web.Application(client_max_size=32 * 1024 * 1024)
        app.router.add_post(route.chat_path, completions)
        runner = web.AppRunner(
            app, access_log=None, handler_cancellation=True, shutdown_timeout=1
        )
        await runner.setup()
        # A real run path often exceeds Linux's 108-byte sockaddr_un limit.
        dir_fd = os.open(logs_dir, os.O_RDONLY | os.O_DIRECTORY)
        try:
            path = f"/proc/self/fd/{dir_fd}/{route.socket_name}"
            await web.UnixSite(runner, path).start()
            os.chmod(path, 0o600)
            yield route
        finally:
            await runner.cleanup()
            (logs_dir / route.socket_name).unlink(missing_ok=True)
            os.close(dir_fd)
