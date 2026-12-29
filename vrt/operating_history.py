"""Public filing-date replay, independent of later API snapshots and review decisions."""

from .operating import history
from .operating_core import adjustments, api_entries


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


def replay(symbol, documents, ledger=None):
    """The signal date is the announcement date. No imputed publication timestamps."""
    visible = {}
    candidates = {}
    for doc in sorted(
        documents,
        key=lambda a: (a["published"], a["period"], a["id"], a.get("retrieved", "")),
    ):
        if doc.get("excluded"):
            continue
        day = doc["published"]
        if doc["period"] > day or doc["symbol"] != symbol:
            raise ValueError(doc["id"])
        visible[doc["period"]] = statement(doc)
        if ledger:
            candidates[doc["period"]] = ledger[(doc["id"], doc["sha256"])]
        x = dict(
            company=dict(symbol=symbol),
            generated_at=day,
            market_cap=None,
            analysis={},
            financial_statements={"filing": list(visible.values())},
        )
        latest = history(x, {"candidates": candidates})[0][0]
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
                    "core",
                    "core_da",
                    "core_da_period",
                    "core_nopat",
                    "adjustments",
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


def update_history(folder, symbol, kind, reports, events=(), income=()):
    import json

    from .store import atomic, digest, dump

    documents = [doc for group in reports.values() for doc in group.values()]
    events = [e for e in events if e["symbol"] == symbol]
    signature = digest(
        [
            4,
            kind,
            events,
            [a["revision"] for a in income],
            sorted(documents, key=lambda d: d["id"]),
        ]
    )
    path = folder / "history" / (symbol.replace(":", "-") + ".json")
    if path.exists() and json.loads(path.read_text())["signature"] == signature:
        return
    ledger = {}
    api = []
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
                documents,
                key=lambda a: (
                    a["published"],
                    a["period"],
                    a["id"],
                    a.get("retrieved", ""),
                ),
            )
            if not a.get("excluded")
        ]
    else:
        ledger = {
            (d["id"], d["sha256"]): list(adjustments(d, events))
            for d in documents
            if not d.get("excluded")
        }
        # API revisions are archived separately from the announcement-date replay.
        api = [a for record in income for a in api_entries(symbol, record, [])]
        results = list(replay(symbol, documents, ledger))
    atomic(
        path,
        dump(
            dict(
                signature=signature,
                symbol=symbol,
                kind=kind,
                rows=results,
                api_candidates=api,
                adjustments=[a for group in ledger.values() for a in group],
            )
        ),
    )
