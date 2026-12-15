"""The JobTrackr API. Runs locally under uvicorn (npm run dev:api) and on AWS Lambda via Mangum."""

import json
from datetime import date
from typing import Annotated

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.followup import draft_follow_up
from app.matilda import ChatClient
from app.settings import get_chat_client, get_today

MAX_BODY_BYTES = 10_000

# No /docs or /openapi.json: this is a single private endpoint, not a public API.
# No slash redirects either: behind API Gateway they would point at its own address, not the site's.
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)


@app.exception_handler(HTTPException)
async def not_found(request: Request, error: HTTPException) -> JSONResponse:
    # Any other path or method gets the same JSON 404 the frontend already understands.
    if error.status_code in (404, 405):
        return JSONResponse({"error": "Not found."}, status_code=404)
    return JSONResponse({"error": str(error.detail)}, status_code=error.status_code)


@app.post("/api/follow-up")
async def follow_up(
    request: Request,
    client: Annotated[ChatClient | None, Depends(get_chat_client)],
    today: Annotated[date, Depends(get_today)],
) -> JSONResponse:
    raw = await request.body()
    if len(raw) > MAX_BODY_BYTES:
        return JSONResponse({"error": "Request too large."}, status_code=413)
    try:
        body = json.loads(raw)
    except (ValueError, RecursionError):  # RecursionError: absurdly deep nesting such as [[[[...
        return JSONResponse({"error": "Invalid JSON."}, status_code=400)
    status, payload = await draft_follow_up(body, client, today)
    return JSONResponse(payload, status_code=status)
