"""Compare two real releases, with publication-date-only earnings replay."""

import csv
import json
import sys
from pathlib import Path
from statistics import median

from vrt.operating import shift


def replay(events):
    # First disclosure per period. Avoid a later restatement of either signal or label.
    known = {}
    for r in sorted(events, key=lambda e: e["asof"]):
        if (
            r.get("core") is None
            or r["period"] > r["asof"]
            or r["period"] != r.get("report_period")
        ):
            continue
        known.setdefault(r["period"], r)
    for p, target in known.items():
        years = [known.get(shift(p, -4 * i)) for i in (1, 2, 3)]
        if not all(years):
            continue
        stamp = years[0]["asof"]
        if not max(y["asof"] for y in years) == stamp < target["asof"]:
            continue
        baseline = years[0]["core"]
        estimate = median(y["core"] for y in years)
        actual = target["core"]
        if not actual:
            continue
        yield [
            stamp,
            p,
            target["asof"],
            baseline,
            estimate,
            actual,
            abs(baseline / actual - 1),
            abs(estimate / actual - 1),
        ]


def write(path, rows):
    with path.open("w", newline="") as f:
        csv.writer(f, lineterminator="\n").writerows(rows)


def run(before, after, out):
    out.mkdir(exist_ok=True, parents=True)
    comparison = [
        [
            "代码",
            "公司",
            "行业",
            "旧完整分",
            "旧分项",
            "原OP2",
            "新OP2",
            "绝对质量",
            "同行相对",
            "财务安全",
            "成长稳定",
            "估值吸引力",
            "原主模型",
            "原盈利口径PE",
            "原估值",
            "原边际",
            "新主估值",
            "新主边际",
            "正常化每股收益",
            "调整因子",
            "调整PE",
            "行业悲观",
            "行业基准",
            "行业乐观",
            "行业基准边际",
            "行业减原估值",
            "系数减10%",
            "系数加10%",
        ]
    ]
    back = [
        [
            "代码",
            "信号公告日",
            "目标期",
            "目标公告日",
            "上期核心利润",
            "三期中位",
            "实现核心利润",
            "上期绝对相对误差",
            "中位绝对相对误差",
        ]
    ]
    for folder in sorted((after / "stocks").iterdir()):
        s = folder.name
        old = json.loads((before / "stocks" / s / "research.json").read_text())
        x = json.loads((folder / "research.json").read_text())
        op = json.loads((after / "operating" / (s + ".json")).read_text())
        prev = json.loads((before / "operating" / (s + ".json")).read_text())
        h = old["valuation_history"][-1]
        new = x["valuation_history"][-1]
        u = x["industry_research"]
        selected = u["models"][u["sector"]]
        case = selected["cases"]["行业调整 PE"]
        inputs = (
            old["valuation_models"]
            .get(old["primary"], {})
            .get("cases", {})
            .get("BASE_CASE", {})
            .get("inputs", {})
        )
        factor = u["factor"]
        sensitivity = [
            case["values"][1] * min(1.6, max(0.6, factor * v)) / factor
            if case["values"][1]
            else None
            for v in (0.9, 1.1)
        ]
        comparison.append(
            [
                s,
                op["name"],
                op["industry"],
                prev["old"],
                old["quality_screen"].get("points"),
                prev["total"],
                *(
                    op[k]
                    for k in [
                        "total",
                        "absolute",
                        "relative",
                        "safety",
                        "growth",
                        "price",
                    ]
                ),
                old["primary"],
                inputs.get("pe")
                if (old["primary"] or "").endswith("_pe") or old["primary"] == "pe_ttm"
                else None,
                h["base_value"],
                h["margin_of_safety"],
                new["base_value"],
                new["margin_of_safety"],
                u["eps"],
                factor,
                selected["pe"][1] if selected["pe"] else None,
                *case["values"],
                case["mos"],
                case["delta"],
                *sensitivity,
            ]
        )
        back.extend([s, *r] for r in replay(op["filing_history"]))
    write(out / "comparison.csv", comparison)
    write(out / "replay.csv", back)
    print("holdouts", len(back) - 1, len(set(r[0] for r in back[1:])))
    if len(back) > 1:
        print("MdAPE", *[median(r[i] for r in back[1:]) for i in [-2, -1]])


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
