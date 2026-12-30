"""Reconcile the private cache, historical replay and two real site builds."""

import csv
import gzip
import json
import sys
from collections import Counter
from pathlib import Path

from vrt.operating_filings import TABLES
from vrt.operating import DA, STOCK, FLOW


def core_comparison(before, site, out):
    """Real release-to-build regression, separate from synthetic fixtures."""
    metrics = "ebit ebitda core core_da core_nopat core_margin core_da_margin core_basic_yield core_da_basic_yield core_nopat_basic_yield core_roic".split()
    strict = "ebit ebitda core core_da nopat ebit_yield ebitda_yield nopat_yield roic".split()
    with (
        (out / "core.csv").open("w", newline="") as report,
        (out / "models.csv").open("w", newline="") as models,
    ):
        companies = csv.writer(report, lineterminator="\n")
        states = csv.writer(models, lineterminator="\n")
        states.writerow(
            [
                "代码",
                "模型",
                "原状态",
                "新状态",
                "原默认",
                "新默认",
                "原基准估值",
                "新基准估值",
            ]
        )
        companies.writerow(
            [
                "代码",
                "公司",
                "版本",
                "期末",
                "EBITDA截止",
                "Core EBITDA截止",
                *["参考_" + k for k in metrics],
                *["正式路径_" + k for k in strict],
                "累计期间缺项",
                "调整与重构待核",
                "缺口层级",
            ]
        )
        for path in sorted((site / "operating").glob("*.json")):
            snaps = [
                json.loads((root / "stocks" / path.stem / "research.json").read_text())
                for root in (before, site)
            ]
            for m in sorted(set().union(*(x["valuation_models"] for x in snaps))):
                pair = [x["valuation_models"].get(m, {}) for x in snaps]
                states.writerow(
                    [
                        path.stem,
                        m,
                        *[v.get("status") for v in pair],
                        *[x["primary"] for x in snaps],
                        *[
                            v.get("cases", {}).get("BASE_CASE", {}).get("value")
                            for v in pair
                        ],
                    ]
                )
            for tag, root in [("发布", before), ("修复", site)]:
                op = json.loads((root / "operating" / path.name).read_text())
                if op["bank"]:
                    continue
                r = op["latest"]
                b = r["beta"]
                missing = [
                    t + " " + k
                    for t in r["terms"]
                    for k in (
                        "FE_INTEREST_EXPENSE",
                        "TOTAL_PROFIT",
                        "NETPROFIT",
                        "INCOME_TAX",
                        "FE_INTEREST_INCOME",
                        "INVEST_INCOME",
                        "ASSET_DISPOSAL_INCOME",
                        "FAIRVALUE_CHANGE_INCOME",
                        "ASSET_IMPAIRMENT_INCOME",
                        "CREDIT_IMPAIRMENT_INCOME",
                    )
                    if op["raw"].get(t, {}).get(k) is None
                ]
                issues = (
                    ["operating.reviewed 及 capital 审核不全"]
                    if r.get("core") is None
                    else []
                )
                if tag == "发布" and "adjustments" not in b:
                    issues.append("operating_beta 无核心桥")
                if b.get("ebit") is None:
                    issues.append("operating.cumulative 缺费用化利息")
                if b.get("ebitda") is None:
                    issues.append("operating_beta.align 无共同期")
                companies.writerow(
                    [
                        op["symbol"],
                        op["name"],
                        tag,
                        r["period"],
                        b.get("ebitda_period"),
                        b.get("core_da_period"),
                        *[b.get(k) for k in metrics],
                        *[r.get(k) for k in strict],
                        "、".join(missing),
                        "。".join(b.get("pending", [])),
                        "、".join(issues),
                    ]
                )
    focus = json.loads((site / "operating" / "SZSE-002027.json").read_text())
    rolling = {r["period"]: r["beta"] for r in focus["rows"] if r["kind"] == "TTM"}
    q, h = rolling["2026-09-30"], rolling["2026-06-30"]
    for actual, expected in [
        (q["ebit"], 4122012543.92),
        (h["ebit"], 4333038829.76),
        (h["da"], 2589821889.49),
        (h["ebitda"], 6922860719.25),
    ]:
        assert abs(actual - expected) < 0.005
    assert [
        a["effect"] for a in q["adjustments"] if a["field"] == "investment_impairment"
    ] == [2152342381.09]
    assert [a["effect"] for a in q["adjustments"] if a["field"] == "disposal_gain"] == [
        -564690100
    ]
    assert q["core_da_period"] == "2026-06-30" and q["core_da"] == h["core"] + h["da"]
    assert abs(q["gap"]) <= 0.02 and abs(h["gap"]) <= 0.02


def ev_regression(site, out):
    baseline = {
        r["代码"]: r
        for r in csv.DictReader(
            (Path(__file__).resolve().parents[1] / "docs/operating/core/core.csv")
            .read_text()
            .splitlines()
        )
        if r["版本"] == "修复"
    }
    counts = Counter()
    with (out / "ev.csv").open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(
            "代码,公司,期末,折摊截止,原核心EBIT,核心EBIT,原核心EBITDA,核心EBITDA,核心NOPAT,基础EV,估算经营EV,审核经营EV,EBIT收益率,EBITDA收益率,NOPAT收益率,季度重构差额,缺项及阻断".split(
                ","
            )
        )
        for path in sorted((site / "operating").glob("*.json")):
            op = json.loads(path.read_text())
            symbol = op["symbol"]
            r = op["latest"]
            if op["bank"]:
                writer.writerow(
                    [symbol, op["name"], r.get("period")]
                    + [None] * 13
                    + ["operating.financial 金融专用，不适用"]
                )
                continue
            b = r["beta"]
            gaps = []
            if r.get("core") is None:
                gaps.append(
                    f"{r['period']} operating.reviewed / capital 缺 reviews、capital_checked、资产与税效审核，正式三项利润及经营EV收益率和倍数不可用"
                )
            if b.get("core") is None or b.get("core_da") is None:
                for t in op["rows"]:
                    if (
                        t["kind"] != "TTM"
                        or t["period"] < str(int(r["period"][:4]) - 1) + "-12-31"
                    ):
                        continue
                    if t != r and not t["period"].endswith(("06-30", "12-31")):
                        continue
                    for end in t["terms"]:
                        v = op["raw"].get(end, {}).get("normalized", {})
                        for k in ["FE_INTEREST_EXPENSE", "TOTAL_PROFIT", "INCOME_TAX"]:
                            if v.get(k) is None:
                                gaps.append(
                                    end
                                    + " "
                                    + k
                                    + " operating.cumulative → bridge/derived"
                                )
                    if (
                        t["period"].endswith(("06-30", "12-31"))
                        and t["beta"].get("da") is None
                    ):
                        for end in t["terms"]:
                            v = op["raw"].get(end, {}).get("normalized", {})
                            missing = [k for k in DA if v.get(k) is None]
                            if missing:
                                gaps.append(
                                    end
                                    + " operating_beta.depreciation "
                                    + ",".join(missing)
                                )
            if b["ev_blockers"]:
                gaps.append(
                    r["period"] + " enterprise_values " + "/".join(b["ev_blockers"])
                )
            if b.get("basic") is None:
                gaps.append(
                    r["period"]
                    + " operating_beta.reference "
                    + ",".join(b["omitted_debt"])
                )
            for k in ("core", "core_da", "core_nopat"):
                counts[k] += int(b.get(k) is not None)
                if b.get(k) is None:
                    gaps.append(k + " 及对应收益率、倍数缺分子")
            tiers = r["ev_tiers"]
            for name, tier in tiers.items():
                ev = tier["value"]
                counts[name] += int(ev is not None)
                for k, profit in (
                    ("ebit", "core"),
                    ("ebitda", "core_da"),
                    ("nopat", "core_nopat"),
                ):
                    value = tier[k + "_yield"]
                    if ev is None or ev <= 0:
                        assert value is None and tier[k + "_multiple"] is None
                    elif (
                        name != "verified"
                        and b.get(profit) is not None
                        and not (
                            name == "estimated"
                            and k == "ebitda"
                            and not b["matched_interest"]
                        )
                    ):
                        assert abs(value - b[profit] / ev) < 1e-10
                        if b[profit] > 0:
                            assert abs(tier[k + "_multiple"] * value - 1) < 1e-9
            if symbol == "SZSE:000333" and r["period"] == "2026-09-30":
                for t in op["rows"]:
                    if t["kind"] == "TTM" and t["period"] in (
                        "2026-06-30",
                        "2026-09-30",
                    ):
                        assert abs(t["beta"]["gap"]) <= 0.02
                        assert t["FIN_INTEREST_COST"] < 0 and t["FIN_FEE_COST"] < 0
            old = baseline[symbol]
            if old["期末"] == r["period"] and symbol in {"SZSE:000333", "SZSE:002027"}:
                for key in ("core", "core_da", "core_nopat"):
                    assert abs(b[key] - float(old["参考_" + key])) < 0.02
            writer.writerow(
                [
                    symbol,
                    op["name"],
                    r["period"],
                    b.get("core_da_period"),
                    old["参考_core"],
                    b.get("core"),
                    old["参考_core_da"],
                    b.get("core_da"),
                    b.get("core_nopat"),
                    *[tiers[k]["value"] for k in ("basic", "estimated", "verified")],
                    *[
                        b["selected_" + k + "_yield"]
                        for k in ("ebit", "ebitda", "nopat")
                    ],
                    b.get("gap"),
                    "；".join(dict.fromkeys(gaps)),
                ]
            )
    print(counts)
    assert counts["core"] >= 35 and counts["core_da"] >= 36


def ledger(folder, before, site, out):
    out.mkdir(exist_ok=True, parents=True)
    core_comparison(before, site, out)
    ev_regression(site, out)
    fields = sorted(
        {k for group in TABLES.values() for k in group.values()} | set(STOCK + FLOW)
    )
    totals = Counter()
    with (
        (out / "reports.csv").open("w", newline="") as report,
        (out / "companies.csv").open("w", newline="") as issuer,
        gzip.open(out / "evidence.csv.gz", "wt", newline="") as field,
    ):
        reports, companies, evidence = [
            csv.writer(f, lineterminator="\n") for f in (report, issuer, field)
        ]
        reports.writerow("代码,期间,公告,披露日,版本,状态,候选行,URL,SHA256".split(","))
        companies.writerow(
            "代码,公司,报告期,年报,半年报,一季报,三季报,候选行,PDF勾稽补入,别名补入,回放次数,EBIT截止,参考EBITDA截止,严格覆盖,参考价值分,参考效率分".split(
                ","
            )
        )
        evidence.writerow(
            "代码,期间,公告,字段,科目,原数,倍率,金额,表,页,核对,披露日,URL,SHA256".split(
                ","
            )
        )
        for f in sorted((site / "operating").glob("*.json")):
            cur = json.loads(f.read_text())
            old = json.loads((before / "operating" / f.name).read_text())
            symbol = cur["symbol"]
            dates = {}
            cnt = Counter()
            for path in sorted((folder / symbol.split(":")[1]).glob("*/*.json")):
                doc = json.loads(path.read_text())
                assert (
                    doc["symbol"] == symbol
                    and doc["period"] == path.parent.name
                    and doc["id"] == path.stem
                )
                p = doc["period"]
                state = doc.get("excluded") or ("候选" if doc["items"] else "解析待查")
                reports.writerow(
                    [
                        symbol,
                        p,
                        doc["id"],
                        doc["published"],
                        doc["version"],
                        state,
                        len(doc["items"]),
                        doc["url"],
                        doc["sha256"],
                    ]
                )
                if doc.get("excluded"):
                    continue
                dates[doc["sha256"]] = doc["published"]
                cnt[p[5:]] += 1
                cnt["items"] += len(doc["items"])
                selected = cur["raw"].get(p, {}).get("document", {})
                items = (
                    selected["items"]
                    if selected.get("id") == doc["id"]
                    else doc["items"]
                )
                for k in fields:
                    entries = [i for i in items if i["field"] == k]
                    for item in entries or [{}]:
                        evidence.writerow(
                            [
                                symbol,
                                p,
                                doc["id"],
                                k,
                                *[
                                    item.get(j)
                                    for j in (
                                        "label",
                                        "printed",
                                        "scale",
                                        "value",
                                        "section",
                                        "page",
                                    )
                                ],
                                item.get("status", "未定位，披露待核"),
                                doc["published"],
                                doc["url"],
                                doc["sha256"],
                            ]
                        )
            events = cur["filing_history"]
            for event in events:
                assert event["period"] <= event["asof"]
                for sha in event.get("revisions", {}).values():
                    assert dates[sha] <= event["asof"]
            for r in cur["raw"].values():
                for k, v in r["sources"].items():
                    if v.startswith("PDF"):
                        cnt["supplement"] += 1
                    elif v == "TRADE_FINASSET_NOTFVTPL":
                        cnt["alias"] += 1
            b = cur["latest"].get("beta", {})
            scores = cur.get("standard_scores", {})
            companies.writerow(
                [
                    symbol,
                    cur["name"],
                    len({e.get("report_period", e["period"]) for e in events}),
                    *[
                        cnt[k]
                        for k in (
                            "12-31",
                            "06-30",
                            "03-31",
                            "09-30",
                            "items",
                            "supplement",
                            "alias",
                        )
                    ],
                    len(events),
                    cur["latest"]["period"] if b.get("ebit") is not None else None,
                    b.get("ebitda_period"),
                    cur["coverage"],
                    *[scores.get(k, {}).get("score") for k in ("价值", "效率")],
                ]
            )
            totals.update(cnt)
            totals["events"] += len(events)
            for name, x in [("前", old), ("后", cur)]:
                for key, score in x["scores"].items():
                    totals[name + key] += int(score["score"] is not None)
                for key in (
                    "ebit",
                    "ebitda",
                    "core",
                    "core_da",
                    "roic",
                    "ev",
                    "fcff",
                    "fcfe",
                    "owner",
                ):
                    totals[name + key] += int(x["latest"].get(key) is not None)
            for key, score in scores.items():
                totals["参考" + key] += int(score["score"] is not None)
            for key, status in b.get("status", {}).items():
                if b.get(key) is not None:
                    basis = "ebitda" if "ebitda" in key else key
                    totals["频率" + b.get("frequency", {}).get(basis, "季度")] += 1
    print(json.dumps(totals, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    ledger(*map(Path, sys.argv[1:]))
