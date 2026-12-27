from types import SimpleNamespace

import pytest

from scripts.notice_index import persist
from scripts.report_index import document, index
from vrt.disclosures import archive, notices
from vrt.providers import event
from vrt.store import ROOT, configure, connect, now, rows


def item(i, day="2023-03-01"):
    return dict(
        codes=[dict(stock_code="000001")],
        art_code="AN" + str(i),
        display_time=day,
        notice_date=day,
        title="示例2022年年度报告" + ("（更正）" if i == 1 else ""),
        columns=[dict(column_name="年报")],
    )


def test_incremental_pages_checkpoint_and_versions(tmp_path):
    calls = []

    def get(url, **params):
        page = params["page_index"]
        calls.append(page)
        batch = (
            [item(i) for i in range(100)] if page == 1 else [item(100, "2022-10-10")]
        )
        return SimpleNamespace(json=lambda: dict(data=dict(list=batch, total_hits=101)))

    db = connect(tmp_path, configure(ROOT / "config"))
    symbol = "SZSE:000001"
    first = next(notices(get, "", "000001", event))
    persist(db, symbol, first[1], dict(page=2, total=101, done=False))
    page = rows(db, symbol, "notice_cursor", now())[0]["cursor"]["page"]
    last = next(notices(get, "", "000001", event, start=page))
    assert last[3] and calls == [1, 2]
    persist(db, symbol, last[1] + last[1], dict(page=1, total=101, done=True))
    announcements, reports = archive(db, symbol, now())
    assert len(announcements) == len(reports) == 101
    assert len({a["url"] for a in reports}) == 101
    assert {r["version"] for r in reports} == {"原披露", "更正"}
    calls.clear()
    assert len(list(notices(get, "", "000001", event, since="2023-03-02"))) == 1
    assert calls == [1]
    with pytest.raises(ValueError, match="证券"):
        next(notices(get, "", "000002", event))
    with pytest.raises(ValueError, match="分页"):
        next(
            notices(
                lambda *a, **k: SimpleNamespace(
                    json=lambda: dict(data=dict(list=[item(1)], total_hits=101))
                ),
                "",
                "000001",
                event,
            )
        )


@pytest.mark.parametrize("budget", [False, True])
def test_official_resume_and_identity(tmp_path, monkeypatch, budget):
    monkeypatch.setattr("scripts.report_index.time.sleep", lambda _: None)

    def doc(i):
        return dict(
            announcementId=str(i),
            secCode="000001",
            orgId="test",
            announcementTime=1677628800000,
            announcementTitle="示例2022年度报告",
            adjunctUrl=f"finalpage/2023-03-01/{i}.PDF",
        )

    with pytest.raises(ValueError):
        document(doc(1), "000001", "other")
    with pytest.raises(ValueError):
        document(
            dict(doc(1), adjunctUrl="finalpage/2023-03-01/2.pdf"), "000001", "test"
        )
    assert document(
        dict(doc(1), adjunctUrl="finalpage/2023-03-01/1.html"), "000001", "test"
    )["url"].endswith(".html")
    attempts = []

    def post(url, data, timeout):
        page = data["pageNum"]
        attempts.append(page)
        if not budget and attempts == [1, 2]:
            raise TimeoutError
        batch = [doc(i) for i in range(30)] if page == 1 else [doc(30)]
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: dict(announcements=batch, totalAnnouncement=31),
        )

    db = connect(tmp_path, configure(ROOT / "config"))
    http = SimpleNamespace(post=post)
    if budget:
        clock = iter([0, 2])
        monkeypatch.setattr(
            "scripts.report_index.time",
            SimpleNamespace(sleep=lambda _: None, monotonic=lambda: next(clock)),
        )
        assert not index(db, "SZSE:000001", "test", http, deadline=1)
    else:
        with pytest.raises(TimeoutError):
            index(db, "SZSE:000001", "test", http)
    index(db, "SZSE:000001", "test", http)
    assert attempts == ([1, 2] if budget else [1, 2, 2])
    result = rows(db, "SZSE:000001", "report_index", now())
    assert len(result[0]["events"]) == 31 and result[0]["indexed"]


def test_report_titles_do_not_include_related_notices():
    for suffix in ("网上说明会的通知", "问询函回复公告", "监管函"):
        assert event("关于2022年年度报告" + suffix) == ("OTHER", None)
    assert event("2022年年度报告（更正）") == ("REVISION", "2022-12-31")
