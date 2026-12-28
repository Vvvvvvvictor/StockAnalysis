"""Public filing-date replay, independent of later API snapshots and review decisions."""

from .operating import history


def statement(doc):
    # Only unique current amounts with explicit units. Single cells may be prior-only.
    fields = {}
    for item in doc["items"]:
        if not item["paired"] or item["value"] is None:
            continue
        if item["section"] not in ("资产负债表", "利润表", "现金流量表", "附注"):
            continue
        fields.setdefault(item["field"], set()).add(item["value"])
    values = {k: next(iter(v)) for k, v in fields.items() if len(v) == 1}
    if "IR_DEPR" in values and "FA_IR_DEPR" in values:
        values["OILGAS_BIOLOGY_DEPR"] = values["FA_IR_DEPR"]
        values["FA_IR_DEPR"] += values["IR_DEPR"]
    if "COMBINED_DA" in values:
        values.pop("FA_IR_DEPR", None)
    return dict(
        values,
        period=doc["period"],
        published=doc["published"],
        revision=doc["sha256"],
        currency="CNY",
        scope="consolidated",
    )


def replay(symbol, documents):
    """The signal date is the announcement date. No imputed publication timestamps."""
    visible = {}
    for doc in sorted(documents, key=lambda a: (a["published"], a["period"], a["id"])):
        if doc.get("excluded"):
            continue
        day = doc["published"]
        if doc["period"] > day or doc["symbol"] != symbol:
            raise ValueError(doc["id"])
        visible[doc["period"]] = statement(doc)
        x = dict(
            company=dict(symbol=symbol),
            generated_at=day,
            market_cap=None,
            analysis={},
            financial_statements={"filing": list(visible.values())},
        )
        latest = history(x, {})[0][0]
        beta = latest["beta"]
        terms = (
            set(latest["terms"])
            | set(beta.get("da_terms", {}))
            | set(beta.get("ebitda_terms", {}))
        )
        yield dict(
            asof=day,
            period=latest["period"],
            report_period=doc["period"],
            announcement=doc["id"],
            status="PENDING_REVIEW",
            revisions={
                t: visible[t]["revision"] for t in sorted(terms) if t in visible
            },
            **{
                k: beta.get(k)
                for k in (
                    "ebit",
                    "da",
                    "da_period",
                    "ebitda",
                    "ebitda_period",
                    "trading",
                    "fcf",
                    "net",
                    "nwc",
                    "roic",
                    "turnover",
                )
            },
            **{
                k: latest.get(k)
                for k in ("ccc", "conversion", "burden", "sales_growth", "fcf_growth")
            },
        )


def update_history(folder, symbol, kind, reports):
    from .store import atomic, digest, dump
    import json

    documents = [doc for group in reports.values() for doc in group.values()]
    signature = digest([2, kind, sorted(documents, key=lambda d: d["id"])])
    path = folder / "history" / (symbol.replace(":", "-") + ".json")
    if path.exists() and json.loads(path.read_text())["signature"] == signature:
        return
    if kind in ("bank", "broker", "financial", "insurance"):
        results = [
            dict(
                asof=a["published"],
                period=a["period"],
                announcement=a["id"],
                status="PENDING_REVIEW",
                fields=statement(a),
            )
            for a in sorted(
                documents, key=lambda a: (a["published"], a["period"], a["id"])
            )
            if not a.get("excluded")
        ]
    else:
        results = list(replay(symbol, documents))
    atomic(
        path, dump(dict(signature=signature, symbol=symbol, kind=kind, rows=results))
    )
