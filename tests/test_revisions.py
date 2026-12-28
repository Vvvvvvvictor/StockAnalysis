import pytest

from vrt.coverage import check_coverage
from vrt.pipeline import refresh_dates
from vrt.providers import FIELDS, quality
from vrt.revisions import blockers, review
from vrt.store import ROOT, configure, connect, save


def test_archived_revision_and_refresh(tmp_path):
    cfg = configure(ROOT / "config")
    db = connect(tmp_path, cfg)
    s, k = "SZSE:000333", "financial_ratios"
    at = "2026-12-27"
    row = dict.fromkeys(FIELDS[k].split(), 1) | dict(
        period="2026-09-30",
        published="2026-10-20",
        updated=None,
        scope="consolidated",
        retrieved="2026-12-02",
    )
    events = [
        dict(
            kind="REVISION", title=title, notice_date="2026-12-01", report_period=period
        )
        for title, period in [
            ("2000年度报告财务数据更正", "2000-12-31"),
            ("2026年第三季度报告格式修订", row["period"]),
            ("2026年第三季度报告文字更正", row["period"]),
            ("2026年第三季度报告补充披露", row["period"]),
            ("2026年第三季度报告净利润重述", row["period"]),
        ]
    ]
    with db:
        save(
            db,
            s,
            "announcements",
            "test",
            [dict(period="2026-12-01", published="2026-12-01", events=events)],
            "2026-12-02",
        )
    info = quality(db, s, k, at, cfg["data_quality"], [row])
    assert info["freshness"] == "FRESH"
    assert len(info["revision_reviews"]) == 2
    assert not refresh_dates(db, s, k, [row], at, "general")
    assert not review(
        events[-1], dict(row, updated="2026-12-03"), ["PARENTNETPROFIT"], at
    )
    assert not review(events[-1], row, ["NETCASH_OPERATE"], at)
    assert not review(events[-1], row, ["PARENTNETPROFIT"], "2026-11-30")


def test_ttm_and_history_consume_different_periods():
    periods = dict(latest="2026-09-30")
    issue = dict(period="2025-09-30", fields=["PARENTNETPROFIT"], kind="重述")
    health = dict(financial_ratios=dict(revision_reviews=[issue]))
    assert blockers("pe_ttm", "pe_ttm", periods, health)
    assert not blockers("forward_pe", "analyst", periods, health)
    issue["period"] = "2024-12-31"
    assert not blockers("pe_ttm", "pe_ttm", periods, health)
    assert blockers("historical_pe", "historical_pe", periods, health)
    assert not blockers(
        "normalized_pe", "internal", dict(periods, sample=["2025-09-30"]), health
    )
    assert blockers(
        "normalized_pe", "internal", dict(periods, sample=["2024-12-31"]), health
    )
    assert blockers(
        "dividend_reference",
        "dividend_reference",
        dict(periods, sample=[dict(year=2024, dps=1)]),
        health,
    )
    issue["period"] = "2000-12-31"
    assert not blockers("historical_pe", "historical_pe", periods, health)


def test_legacy_gate_diagnosis():
    prior = dict(
        successful={"X": ["pe_ttm"]},
        counts={"默认可算": 1, "默认成功": 0, "至少一个成功": 1},
    )
    report = dict(
        core=1,
        required=1,
        successful={"X": []},
        displayed={},
        preferred={"X": "pe_ttm"},
        reasons={"X": {"pe_ttm": "修订待核"}},
        counts={"核心齐全": 1, "默认可算": 0, "默认成功": 0, "至少一个成功": 0},
    )
    with pytest.raises(
        ValueError, match="默认可算 1 → 0.*至少一个成功 1 → 0.*X pe_ttm 修订待核"
    ):
        check_coverage(report, prior)


def test_historical_mapping_upgrade_only_missing_columns():
    from vrt.pipeline import mapping_gaps

    for key, field in [
        ("balance_details", "CONTRACT_ASSET"),
        ("cash_details", "IR_DEPR"),
    ]:
        current = dict.fromkeys(FIELDS[key].split()) | {"period": "2026-09-30"}
        old = current | {"period": "2026-06-30"}
        del old[field]
        assert mapping_gaps(key, [current, old], "consumer") == {"2026-06-30"}
        old[field] = None
        assert not mapping_gaps(key, [current, old], "consumer")
