"""Keeps other websites away from the server."""
from starlette.datastructures import Headers
from starlette.responses import JSONResponse


class BlockOtherWebsites:
    """
    Refuse requests that come from a page of another website.

    The browser says which page a request comes from ("Origin"). Without this check, any
    website you visit could send files to the server, even if it can't read the answer.

    This is a plain ASGI class on purpose. The shorter `@app.middleware` form can hide
    from the server that you pressed Stop.
    """

    def __init__(self, app, own_pages: set[str]):
        self.app = app
        self.own_pages = own_pages

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            origin = Headers(scope=scope).get("origin")
            if origin is not None and origin not in self.own_pages:
                refusal = JSONResponse({"detail": "Other websites can't use this app."}, status_code=403)
                await refusal(scope, receive, send)
                return
        await self.app(scope, receive, send)
