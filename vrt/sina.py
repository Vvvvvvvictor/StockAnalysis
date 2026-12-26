"""Read-only fallback evidence. Sina does not echo the security or revision lineage."""

from datetime import datetime

from .store import CN

URL = "https://quotes.sina.cn/cn/api/openapi.php/CompanyFinanceService.getFinanceReport2022"
FIELDS = {
    "经营活动产生的现金流量净额": "NETCASH_OPERATE",
    "投资活动产生的现金流量净额": "NETCASH_INVEST",
    "筹资活动产生的现金流量净额": "NETCASH_FINANCE",
    "销售商品、提供劳务收到的现金": "SALES_SERVICES",
    "购买商品、接受劳务支付的现金": "BUY_SERVICES",
    "支付给职工以及为职工支付的现金": "PAY_STAFF_CASH",
    "支付的各项税费": "PAY_ALL_TAX",
    "现金及现金等价物净增加额": "CCE_ADD",
    "期初现金及现金等价物余额": "BEGIN_CCE",
    "期末现金及现金等价物余额": "END_CCE",
}


def compare(payload, anchors, at):
    reports = payload["result"]["data"]["report_list"]
    results = {}
    for anchor in anchors:
        period = anchor["period"]
        report = reports.get(period.replace("-", ""))
        if not report:
            continue
        if (
            report["rType"] != "合并期末"
            or report["rCurrency"] != "CNY"
            or report["data_source"] != "定期报告"
        ):
            raise ValueError("scope")
        published = (
            datetime.strptime(report["publish_date"], "%Y%m%d").date().isoformat()
        )
        updated = datetime.fromtimestamp(report["update_time"], CN).isoformat()
        if published > at[:10] or updated > at:
            continue
        values = {}
        for a in report["data"]:
            key = FIELDS.get(a["item_title"])
            if not key or a["item_value"] in (None, "", "-"):
                continue
            if key in values or a["item_source"] != "llb":
                raise ValueError("cash classification")
            values[key] = float(a["item_value"])
        conflict = published != anchor["published"] or any(
            abs(anchor[k] - v) > 0.01
            for k, v in values.items()
            if anchor.get(k) is not None
        )
        results[period] = dict(
            status="SOURCE_CONFLICT" if conflict else "PENDING_REVIEW",
            published=published,
            updated=updated,
            fields=sorted(values),
        )
    return results
