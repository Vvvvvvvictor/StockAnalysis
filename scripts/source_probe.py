"""Retain raw audit evidence outside the repository. Never import a fallback implicitly."""

import json
import subprocess
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import requests

from vrt import sina
from vrt.providers import session
from vrt.store import ROOT, atomic, configure, dump, now


def probe(folder, group):
    cfg = configure(ROOT / "config")["providers"]
    http = requests.Session()
    end_day = session(now()[:10])
    start_day = str(int(end_day[:4]) - 10) + end_day[4:].replace("-02-29", "-02-28")
    folder.mkdir(parents=True, exist_ok=True)
    for s, kind in sorted(cfg["types"].items()):
        code = s.split(":")[1]
        sh = s.startswith("SSE")
        ticker = ("sh" if sh else "sz") + code
        tasks = {}
        if group == "datacenter":
            for key, report in cfg["reports"].items():
                if key == "macro_data":
                    continue
                field, value = "SECURITY_CODE", code
                if isinstance(report, dict):
                    field, value = "SECUCODE", code + (".SH" if sh else ".SZ")
                    report = report["bank" if kind == "bank" else "general"]
                tasks[key] = (
                    cfg["providers"][group],
                    dict(
                        reportName=report,
                        columns="ALL",
                        sortColumns="REPORT_DATE",
                        sortTypes=-1,
                        pageSize=40,
                        filter=f'({field}="{value}")',
                    ),
                )
        elif group == "reports":
            end = date.fromisoformat(now()[:10])
            tasks[group] = (
                cfg["providers"][group],
                dict(
                    pageSize=100,
                    pageNo=1,
                    code=code,
                    beginTime=str(end - timedelta(days=180)),
                    endTime=str(end),
                    qType=0,
                ),
            )
        elif group == "sina":
            for src in ["llb", "lrb", "fzb"]:
                tasks[src] = (
                    sina.URL,
                    dict(paperCode=code, source=src, type=0, page=1, num=40),
                )
        elif group == "tencent":
            tasks[group] = (cfg["providers"][group] + ticker, {})
        elif group == "ths":
            tasks[group] = (f"https://basic.10jqka.com.cn/{code}/finance.html", {})
        elif group == "baostock":
            tasks[group] = ("", dict(symbol=ticker, start=start_day, end=end_day))
        else:
            raise ValueError(group)
        for key, (url, params) in tasks.items():
            path = folder / f"{code}-{key}.json"
            old = json.loads(path.read_text()) if path.exists() else {}
            if (
                old.get("status") == 200
                and old["at"][:10] == now()[:10]
                and old.get("params") == params
            ):
                continue
            time.sleep(0.75)
            item = dict(at=now(), url=url, params=params, code=code)
            if old:
                item["previous_attempts"] = [
                    *old.get("previous_attempts", []),
                    dict(at=old["at"], status=old["status"]),
                ]
            try:
                if group == "baostock":
                    r = subprocess.run(
                        [
                            sys.executable,
                            "-m",
                            "vrt.bao",
                            ticker[:2] + "." + code,
                            start_day,
                            end_day,
                        ],
                        capture_output=True,
                        timeout=100,
                    )
                    if r.returncode:
                        item.update(
                            status="查询失败",
                            error=r.stderr.decode(errors="replace")[-250:],
                        )
                    else:
                        item.update(status=200, data=json.loads(r.stdout))
                else:
                    r = http.get(url, params=params, timeout=20)
                    item.update(status=r.status_code)
                    item["data"] = (
                        r.content.decode("gb18030", errors="replace")
                        if group in ("ths", "tencent")
                        else r.json()
                    )
            except (
                requests.RequestException,
                subprocess.TimeoutExpired,
                ValueError,
            ) as exc:
                item.update(status=type(exc).__name__)
            atomic(path, dump(item))
            print(code, key, item["status"], flush=True)


if __name__ == "__main__":
    probe(Path(sys.argv[1]), sys.argv[2])
