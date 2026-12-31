import json
import os
import secrets
import time
from collections import deque

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from vrt.snapshot import check

from .service import TASKS, research


def server(cfg, data, site):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    config = cfg["app"]
    params = config["llm"]
    token = os.environ["VRT_ACCESS_TOKEN"]
    if len(token) < 24 or not params["enabled"] or "*" in params["origins"]:
        raise ValueError("check enabled, token and origins")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=params["origins"],
        allow_methods=["POST"],
        allow_headers=["Authorization", "Content-Type"],
    )
    calls = deque()

    @app.post("/research")
    async def run(request: Request):
        if not secrets.compare_digest(
            request.headers.get("authorization", "").encode(),
            ("Bearer " + token).encode(),
        ):
            raise HTTPException(401)
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 8192:
                raise HTTPException(413)
            body.extend(chunk)
        try:
            obj = json.loads(body)
            s = obj["symbol"]
            task = obj["task"]
            custom = obj.get("custom", "")
            if (
                s not in cfg["stocks"]
                or task not in TASKS
                or not isinstance(custom, str)
            ):
                raise ValueError
        except (ValueError, TypeError, KeyError):
            raise HTTPException(422)
        while calls and calls[0] < time.monotonic() - 60:
            calls.popleft()
        if len(calls) >= params["requests_per_minute"]:
            raise HTTPException(429)
        calls.append(time.monotonic())
        folder = site / "stocks" / s.replace(":", "-")
        x = json.loads((folder / "research.json").read_text())
        check(x)
        requested = obj.get("snapshot_id")
        # The CLI uses the underlying valuation, the page uses its peer-enriched export.
        if requested != x["snapshot_id"]:
            if not requested or requested != x.get("source_snapshot_id"):
                raise HTTPException(409)
            x = json.loads((folder / (requested + ".json")).read_text())
            check(x)
        if x["snapshot_id"] != requested or x["company"]["symbol"] != s:
            raise HTTPException(409)
        if obj.get("history"):
            return [
                json.loads(f.read_text())
                for f in sorted(
                    (data / "research" / s.replace(":", "-")).glob("*/*/report.json")
                )[-10:]
            ]
        try:
            return await run_in_threadpool(research, config, data, x, task, custom)
        except ValueError:
            raise HTTPException(422, "Check configuration and budget")
        except RuntimeError:
            raise HTTPException(502, "Provider failure")

    app.mount("/", StaticFiles(directory=site, html=True))
    return app
