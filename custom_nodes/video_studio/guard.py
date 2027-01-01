"""Lets only the people with the key in when ComfyUI is reached through a Cloudflare address. ComfyUI itself has no login."""
import secrets

from aiohttp import web

COOKIE = "video_studio_key"
NO_COPY = "Cloudflare-CDN-Cache-Control"
DAY = 24 * 60 * 60


def _same(sent, key):
    return secrets.compare_digest(sent.encode("utf-8", "replace"), key.encode())


async def keep_page_files(request, response):
    """One lost file leaves the page at its logo. So the browser of a visitor with the key keeps the others, and a reload fetches only what is missing.

    Runs just before an answer leaves: only then is it known whether a file was found. New content of a file has a new name.
    """
    if NO_COPY in response.headers and request.path.startswith("/assets/") and response.status in (200, 304):
        response.headers["Cache-Control"] = f"private, max-age={DAY}, immutable"  # immutable: Firefox would ask again at every reload


def guard(key):
    @web.middleware
    async def middleware(request, handler):
        # Cloudflare adds Cf-Ray to every request, so a visitor cannot leave it out
        if "Cf-Ray" not in request.headers and not request.host.endswith(".trycloudflare.com"):
            return await handler(request)
        if _same(request.query.get("key", ""), key):  # the link of the notebook: remember the key and take it out of the address bar
            response = web.Response(status=302, headers={"Location": "/"})
            response.set_cookie(COOKIE, key, max_age=DAY, httponly=True, secure=True, samesite="Lax")
            return response
        if _same(request.cookies.get(COOKIE, ""), key):
            response = await handler(request)
            response.headers[NO_COPY] = "no-store"  # a copy at Cloudflare would be open to everybody. These addresses had no cache on 2026-12-31
            return response
        return web.Response(status=403, text="Open the whole link that the notebook shows. It ends with a key.")
    return middleware
