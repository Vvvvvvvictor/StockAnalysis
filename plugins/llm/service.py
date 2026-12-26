import json
import os
import threading
from pathlib import Path
from urllib.parse import urlparse

import requests
import yaml

from vrt.store import atomic, digest, dump, now

PROMPTS = Path(__file__).parent / "prompts"
TASKS = yaml.safe_load((PROMPTS / "tasks.yaml").read_text())
VERSION = "3.0"
lock = threading.Lock()


def prompt(x, url, task="", custom=""):
    return "\n".join(
        [
            x["company"]["symbol"] + " " + x["company"]["name"],
            x["generated_at"],
            x["snapshot_id"],
            url,
            *x["sources"],
            (PROMPTS / "research.md").read_text(),
            TASKS[task or next(iter(TASKS))],
            custom,
        ]
    )


def analyze(c, text):
    p = c["provider"]
    model = c["model"]
    base = c["api_base_url"].rstrip("/")
    key = os.environ[c["api_key_env"]]
    u = urlparse(base)
    if u.scheme != "https" and not (
        u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1")
    ):
        raise ValueError("HTTPS required")
    if not model or not key:
        raise ValueError("missing credentials")
    n = c["max_output_tokens"]
    messages = [dict(role="user", content=text)]
    effort = c.get("reasoning_effort")
    if effort and (
        p not in ("openai", "openai_compatible")
        or "reasoning_effort" not in c["capabilities"]
    ):
        raise ValueError("unsupported reasoning effort")
    if p == "anthropic":
        endpoint = "/messages"
        headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
        payload = dict(model=model, messages=messages, max_tokens=n)
    elif p == "gemini":
        endpoint = f"/models/{model}:generateContent"
        headers = {"x-goog-api-key": key}
        payload = dict(
            contents=[dict(parts=[dict(text=text)])],
            generationConfig=dict(maxOutputTokens=n),
        )
    elif p in ("openai", "openai_compatible"):
        endpoint = "/chat/completions"
        headers = {"Authorization": "Bearer " + key}
        payload = dict(model=model, messages=messages)
        payload[
            "max_completion_tokens"
            if p == "openai" or "max_completion_tokens" in c["capabilities"]
            else "max_tokens"
        ] = n
        if effort:
            payload["reasoning_effort"] = effort
    else:
        raise ValueError("unsupported provider")
    r = requests.post(
        base + endpoint,
        headers=headers,
        json=payload,
        timeout=c["timeout"],
        allow_redirects=False,
    )
    r.raise_for_status()
    obj = r.json()
    if p == "anthropic":
        result = "\n".join(a["text"] for a in obj["content"] if a["type"] == "text")
    elif p == "gemini":
        result = "\n".join(
            a["text"] for a in obj["candidates"][0]["content"]["parts"] if "text" in a
        )
    else:
        result = obj["choices"][0]["message"]["content"]
    if not result:
        raise ValueError("empty result")
    return result, obj.get("usage", obj.get("usageMetadata"))


def research(app, data, x, task="", custom=""):
    c = app["llm"]
    if not c["enabled"]:
        raise ValueError("LLM disabled")
    slug = x["company"]["symbol"].replace(":", "-")
    url = app["public_url"].rstrip("/") + "/stocks/" + slug + "/research.html"
    payload=dict(x)
    if "latest_quarter" in x:
        payload.pop("financial_statements",None)
        payload["valuation_history"]=x["valuation_history"][-10:]
        payload["announcements"]=x["announcements"][:10]
        payload["financial_metrics"]=x["financial_metrics"][:24]
        payload["scope_note"]="API 摘要省略原始报表，保留最近 24 期指标、10 个运行和 10 日公告记录。"
    text = prompt(x, url, task, custom) + "\n" + dump(payload)
    if len(text.encode()) > c["max_input_bytes"]:
        raise ValueError("input budget exceeded")
    folder = data / "research" / slug
    key = digest([text, c, VERSION])
    with lock:
        cache = folder / (key + ".json")
        if c["cache_enabled"] and cache.exists():
            return json.loads(cache.read_text())
        at = now()
        dest = folder / at[:10] / (at[11:26].replace(":", "") + "-" + key[:10])
        meta = dict(
            symbol=x["company"]["symbol"],
            snapshot_id=x["snapshot_id"],
            date=at,
            model=c["model"],
            provider=c["provider"],
            task=task or next(iter(TASKS)),
            prompt_version=VERSION,
            cost=None,
            status="FAILED",
            usage=None,
        )
        try:
            result, usage = analyze(c, text)
        except Exception:
            atomic(dest / "metadata.json", dump(meta))
            raise RuntimeError("LLM provider failure") from None
        meta.update(status="SUCCESS", usage=usage)
        report = dict(meta, analysis=result, review_status="PENDING_REVIEW")
        atomic(dest / "metadata.json", dump(meta))
        atomic(dest / "report.md", result)
        atomic(dest / "report.json", dump(report))
        if c["cache_enabled"]:
            atomic(cache, dump(report))
        return report
