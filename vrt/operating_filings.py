"""Extract candidates only. Never approve an accounting classification."""

import hashlib
import json
import re
import subprocess
from decimal import Decimal

BALANCE = {
    "货币资金": "MONETARYFUNDS",
    "交易性金融资产": "TRADE_FINASSET_NOTFVTPL",
    "应收票据": "NOTE_RECE",
    "应收账款": "ACCOUNTS_RECE",
    "应收款项融资": "FINANCE_RECE",
    "合同资产": "CONTRACT_ASSET",
    "预付款项": "PREPAYMENT",
    "存货": "INVENTORY",
    "其他流动资产": "OTHER_CURRENT_ASSET",
    "其他流动负债": "OTHER_CURRENT_LIAB",
    "应付票据": "NOTE_PAYABLE",
    "应付账款": "ACCOUNTS_PAYABLE",
    "预收款项": "ADVANCE_RECEIVABLES",
    "合同负债": "CONTRACT_LIAB",
    "短期借款": "SHORT_LOAN",
    "长期借款": "LONG_LOAN",
    "应付债券": "BOND_PAYABLE",
    "租赁负债": "LEASE_LIAB",
    "一年内到期的非流动负债": "NONCURRENT_LIAB_1YEAR",
    "一年内到期的非流动资产": "NONCURRENT_ASSET_1YEAR",
    "其他非流动资产": "OTHER_NONCURRENT_ASSET",
    "其他非流动金融资产": "OTHER_NONCURRENT_FINASSET",
    "其他权益工具投资": "OTHER_EQUITY_INVEST",
    "债权投资": "CREDITOR_INVEST",
    "其他债权投资": "OTHER_CREDITOR_INVEST",
    "长期股权投资": "LONG_EQUITY_INVEST",
    "商誉": "GOODWILL",
    "负债合计": "TOTAL_LIABILITIES",
    "所有者权益合计": "TOTAL_EQUITY",
    "流动资产合计": "TOTAL_CURRENT_ASSETS",
    "流动负债合计": "TOTAL_CURRENT_LIAB",
    "贷款和垫款": "LOAN_ADVANCE",
    "资产总额": "TOTAL_ASSETS",
    "发放贷款和垫款": "LOAN_ADVANCE",
    "吸收存款": "ACCEPT_DEPOSIT",
    "代理买卖证券款": "AGENT_TRADE_SECURITY",
    "资产总计": "TOTAL_ASSETS",
    "负债和所有者权益总计": "LIAB_EQUITY",
    "负债和股东权益总计": "LIAB_EQUITY",
    "少数股东权益": "MINORITY_EQUITY",
}
INCOME = {
    "利息收入": "FE_INTEREST_INCOME",
    "财务费用": "FINANCE_EXPENSE",
    "营业成本": "OPERATE_COST",
    "税金及附加": "OPERATE_TAX_ADD",
    "销售费用": "SALE_EXPENSE",
    "管理费用": "MANAGE_EXPENSE",
    "研发费用": "RESEARCH_EXPENSE",
    "营业利润": "OPERATE_PROFIT",
    "利息净收入": "INTEREST_NI",
    "手续费及佣金净收入": "FEE_COMMISSION_NI",
    "少数股东损益": "MINORITY_INTEREST",
    "归属于母公司股东的净利润": "PARENT_NETPROFIT",
    "信用减值损失": "CREDIT_IMPAIRMENT_INCOME",
    "资产处置收益": "ASSET_DISPOSAL_INCOME",
    "公允价值变动收益": "FAIRVALUE_CHANGE_INCOME",
    "其他收益": "OTHER_INCOME",
    "营业外收入": "NONBUSINESS_INCOME",
    "营业外支出": "NONBUSINESS_EXPENSE",
    "利润总额": "TOTAL_PROFIT",
    "所得税费用": "INCOME_TAX",
    "净利润": "NETPROFIT",
    "利息费用": "FE_INTEREST_EXPENSE",
    "投资收益": "INVEST_INCOME",
    "营业总收入": "TOTAL_OPERATE_INCOME",
    "资产减值损失": "ASSET_IMPAIRMENT_INCOME",
}
CASH = {
    "投资活动产生的现金流量净额": "NETCASH_INVEST",
    "筹资活动产生的现金流量净额": "NETCASH_FINANCE",
    "取得借款收到的现金": "RECEIVE_LOAN_CASH",
    "偿还债务支付的现金": "PAY_DEBT_CASH",
    "子公司支付给少数股东的股利、利润": "SUBSIDIARY_PAY_DIVIDEND",
    "经营活动产生的现金流量净额": "NETCASH_OPERATE",
    "购建固定资产、无形资产和其他长期资产支付的现金": "CONSTRUCT_LONG_ASSET",
    "期末现金及现金等价物余额": "END_CCE",
}
NOTES = {
    "固定资产折旧、油气资产折耗、生产性生物资产折旧": "FA_IR_DEPR",
    "固定资产折旧": "FA_IR_DEPR",
    "投资性房地产折旧及摊销": "IR_DEPR",
    "投资性房地产折旧摊销": "IR_DEPR",
    "投资性房地产折旧": "IR_DEPR",
    "使用权资产折旧费": "USERIGHT_ASSET_AMORTIZE",
    "使用权资产摊销": "USERIGHT_ASSET_AMORTIZE",
    "使用权资产折旧": "USERIGHT_ASSET_AMORTIZE",
    "无形资产摊销": "IA_AMORTIZE",
    "长期待摊费用摊销": "LPE_AMORTIZE",
    "折旧和摊销": "COMBINED_DA",
    "折旧及摊销": "COMBINED_DA",
    "折旧与摊销": "COMBINED_DA",
    "长期资产的折旧与摊销": "LONG_ASSET_DA",
    "长期股权投资减值损失": "EQUITY_IMPAIRMENT",
    "权益法核算的长期股权投资收益": "EQUITY_METHOD_INCOME",
    "利息费用": "FE_INTEREST_EXPENSE",
    "租赁负债利息费用": "LEASE_INTEREST",
    "商誉减值损失": "GOODWILL_IMPAIRMENT",
    "固定资产减值损失": "FIXED_IMPAIRMENT",
    "存货的减少": "INVENTORY_REDUCE",
    "政府补助": "GOVERNMENT_GRANTS",
    "当期所得税费用": "CURRENT_TAX",
    "递延所得税费用": "DEFERRED_TAX",
    "支付的租赁负债本金和利息": "LEASE_PAYMENT",
    "受限货币资金": "RESTRICTED_CASH",
    "受限资金": "RESTRICTED_CASH",
    "受限制的货币资金": "RESTRICTED_CASH",
    "理财产品": "WEALTH_PRODUCTS",
    "定期存款": "TIME_DEPOSITS",
    "一年内到期的租赁负债": "CURRENT_LEASE",
    "一年内到期的长期借款": "CURRENT_LOAN",
    "一年内到期的应付债券": "CURRENT_BONDS",
    "经营性应收项目的减少": "OPERATE_RECE_REDUCE",
    "经营性应付项目的增加": "OPERATE_PAYABLE_ADD",
}
TABLES = {
    "资产负债表": BALANCE,
    "利润表": INCOME,
    "现金流量表": CASH,
    "附注": NOTES,
    "非经常性损益": {"合计": "NONRECURRING", "非经常性损益合计": "NONRECURRING"},
}
AMOUNT = re.compile(
    r"(?<![\d.,])(?:[-−]?\d{1,3}(?:,\d{3})+(?:\.\d+)?|[-−]?\d+\.\d+)(?![\d,%])"
)
UNIT = re.compile(r"(?:单位[：:为]?|人民币)(?:人民币)?(百万|万|千|亿)?元")
SCALE = {None: 1, "百万": 1000000, "千": 1000, "万": 10000, "亿": 100000000}


def statement_items(text, period):
    section = None
    unit = None
    remaining = 0
    supplemental = 0
    items = []
    for page, body in enumerate(text.split("\f"), 1):
        lines = body.splitlines()
        for i, line in enumerate(lines):
            compact = re.sub(r"\s", "", line)
            compact = compact.removeprefix("未经审计")
            if not compact:
                continue
            if (
                "将净利润调节为经营活动现金流量" in compact
                or "现金流量表补充资料" in compact
            ):
                supplemental = 40
            else:
                supplemental -= 1
            if (
                re.fullmatch(
                    r"(?:[一二三四五六七八九十0-9]+[、.])?母公司财务报表.*(?:附注|注释)",
                    compact,
                )
                and len(compact) < 32
            ):
                return items
            if (
                re.fullmatch(
                    r".{0,12}(?:母公司|公司)(资产负债表|利润表|现金流量表)(?:[（(]续[）)])?",
                    compact,
                )
                and "合并" not in compact
            ):
                section = None
                continue
            match = re.fullmatch(
                r"(?:\d+[、.]|\d{4}年度)?合并(及公司)?(年初到报告期末|年初至报告期末)?(资产负债表|利润表|现金流量表)(?:[（(]续[）)])?",
                compact,
            )
            if match:
                section = match[3]
                if match[1] and not re.search(
                    r"合并\s+合并\s+公司", "\n".join(lines[i : i + 10])
                ):
                    section = None
                if (
                    section != "资产负债表"
                    and period.endswith("09-30")
                    and not match[2]
                    and not re.search(
                        period[:4] + r"年1[-—至]9月|年初至报告期末",
                        "".join("".join(lines[i + 1 : i + 8]).split()),
                    )
                ):
                    section = None
                remaining = 150
                if "续" not in compact:
                    unit = None
            elif re.search(r"(合并|母公司|公司)(所有者|股东)权益变动表", compact):
                section = None
            elif (
                re.search("非经常性损益项目及金额|非经常性损益明细表", compact)
                and len(compact) < 30
            ):
                section = "非经常性损益"
                remaining = 45
                unit = None
            elif (
                re.search(
                    "合并财务报表项目|现金流量表补充资料|将净利润调节为经营活动现金流量",
                    compact,
                )
                and len(compact) < 40
            ):
                section = "附注"
            if section != "附注":
                remaining -= 1
                if remaining < 0:
                    section = None
            if not section:
                continue
            m = UNIT.search(compact)
            if m:
                unit = SCALE[m[1]]
            amounts = list(AMOUNT.finditer(line))
            if not amounts:
                continue
            label = re.sub(r"\s", "", line[: amounts[0].start()])
            label = re.sub(
                r"^(?:[一二三四五六七八九十]+、)?(?:其中|加|减)?[：:]?", "", label
            )
            label = re.sub(r"[（(](?:亏损|净亏损|损失|增加|减少).*?[）)]", "", label)
            label = re.sub(
                r"(?:[一二三四五六七八九十]*[（(]?\d+[）)]?|[一二三四五六七八九十]+、\d+)$",
                "",
                label,
            )
            if not label and i and i + 1 < len(lines):
                label = re.sub(r"\s", "", lines[i - 1] + lines[i + 1])
            if (
                section == "附注"
                and supplemental > 0
                and label.startswith("固定资产折旧、油气")
            ):
                label = "固定资产折旧、油气资产折耗、生产性生物资产折旧"
            if label not in TABLES[section]:
                continue
            if (
                section == "附注"
                and ("折旧" in label or "摊销" in label)
                and supplemental <= 0
            ):
                continue
            if section == "非经常性损益" and period.endswith("09-30"):
                continue
            key = TABLES[section][label]
            if section == "附注" and len(amounts) > 2:
                continue
            if key == "NETPROFIT" and i and "归属于母公司" in lines[i - 1]:
                continue
            amount = amounts[0].group()
            if amounts[0].start() and line[amounts[0].start() - 1] in "(（":
                amount = "-" + amount
            value = Decimal(amount.replace(",", "").replace("−", "-"))
            items.append(
                dict(
                    field=key,
                    label=label,
                    page=page,
                    section=section,
                    excerpt=line.strip(),
                    printed=str(value),
                    scale=unit,
                    value=float(value * unit) if unit else None,
                    column="current" if len(amounts) == 2 else "unresolved",
                    comparison_printed=line[amounts[1].start() : amounts[1].end()]
                    if len(amounts) == 2
                    else None,
                    basis="stock"
                    if section == "资产负债表"
                    or key
                    in {
                        "END_CCE",
                        "CURRENT_LEASE",
                        "CURRENT_LOAN",
                        "CURRENT_BONDS",
                        "TIME_DEPOSITS",
                        "WEALTH_PRODUCTS",
                        "RESTRICTED_CASH",
                    }
                    else "ytd",
                    status="PENDING_REVIEW",
                    paired=len(amounts) == 2,
                )
            )
            if section == "非经常性损益":
                section = None
    return items


def extract(text, period):
    items = statement_items(text, period)
    # Some supplements leave both amortisation rows blank after a separate lease row.
    # Preserve the reported subtotal and the blank-row evidence, never add share payments.
    for item in items.copy():
        if item["field"] != "USERIGHT_ASSET_AMORTIZE" or not item["paired"]:
            continue
        page = text.split("\f")[item["page"] - 1]
        if not re.search(r"(?m)^\s*无形资产摊销[ \t—-]*\n[ \t]*长期待摊费用摊销[ \t—-]*$", page):
            continue
        amounts = [a for a in items if a["page"] == item["page"]
                   and a["field"] in ("FA_IR_DEPR", "LONG_ASSET_DA")
                   and a["paired"] and a["scale"] and a["scale"] == item["scale"]]
        if len(amounts) == 1:
            base = amounts[0]
            items.append(dict(base, field="SUPPLEMENT_DA", label=base["label"],
                              excerpt=base["excerpt"] + " / " + item["excerpt"] +
                              " / 无形资产摊销及长期待摊费用摊销栏空白或横线",
                              lease=item["value"]))
    return items


def finance_lines(text, period):
    """Parenthesized expenses in combined group/company statements, CNY thousands."""
    for page, body in enumerate(text.split("\f"), 1):
        compact = re.sub(r"\s", "", body)
        if "人民币千元" not in compact:
            continue
        fields = {}
        checks = {}
        if (
            "合并及公司利润表" in compact
            and "合并合并公司公司" in compact
            and "营业总收入" in compact
            and period[:4] + "年" in compact
            and (not period.endswith("09-30") or "年1-9月" in compact)
        ):
            for label, key in (
                ("营业总收入", "TOTAL_OPERATE_INCOME"),
                ("营业利润", "OPERATE_PROFIT"),
                ("投资收益", "INVEST_INCOME"),
            ):
                anchor = re.search(
                    r"^\s*(?:[一二三]、)?" + label + r"\s+(?:四\(\d+\)\s+)?([\d,]+)\s+",
                    body,
                    re.M,
                )
                if anchor:
                    checks[key] = int(anchor[1].replace(",", "")) * 1000
            fields = {
                "利息支出": "FIN_INTEREST_COST",
                "手续费及佣金支出": "FIN_FEE_COST",
            }
        if "本集团除金融业务" in body and "汇兑损益" in body:
            fields = {"汇兑损益": "FX_RESULT", "其他": "OTHER_FIN_RESULT"}
            body = body.split("本集团除金融业务", 1)[-1]
            body = "\n".join(
                body.splitlines()[
                    : next(
                        i
                        for i, line in enumerate(body.splitlines())
                        if "汇兑损益" in line
                    )
                    + 2
                ]
            )
        if (
            "专项补助" in compact
            and "进项税加计扣除" in compact
            and "其他收益" in compact
        ):
            fields = {"专项补助": "SPECIAL_GRANTS", "进项税加计扣除": "VAT_CREDIT"}
        for label, key in fields.items():
            hits = [
                line
                for line in body.splitlines()
                if re.match(r"^\s*(?:加：)?" + label + r"\s+", line)
            ]
            if len(hits) != 1:
                continue
            line = hits[0].strip()
            match = re.search(
                r"\s+(?:四\(\d+\)\s+)?(\([\d,]+\)|[\d,]+)\s+\(?[\d,]+\)?(?:\s|$)", line
            )
            if not match:
                continue
            printed = match[1]
            if key.endswith("_COST") and not printed.startswith("("):
                continue
            yield dict(
                checks=checks,
                section="利润表" if key.endswith("_COST") else "附注",
                page=page,
                label=label,
                field=key,
                value=int(printed.replace(",", "").strip("()"))
                * 1000
                * (-1 if printed.startswith("(") else 1),
                scale=1000,
                printed=printed,
                excerpt=line,
                column="current",
                basis="ytd",
                paired=True,
                status="PENDING_REVIEW",
            )


def deposit_lines(text):
    """Only the book value in the other non-current assets note, never bank cash."""
    money = r"[\d,]+\.\d{2}"
    for page, body in enumerate(text.split("\f"), 1):
        block = re.search(
            r"\d+\s*[、.]\s*其他非流动资产\s*\n(.{1,1100}?合计[^\n]+)", body, re.S
        )
        if not block:
            continue
        note = block[1]
        if not re.search(r"单位[：:]\s*元", note) or "账面价值" not in note:
            continue
        match = re.search(r"定期存款及\s*((?:" + money + r"\s*){4})大额存单", note)
        totals = re.findall(money, note.split("合计")[-1])
        if not match or len(totals) != 4:
            continue
        values = re.findall(money, match[1])
        amount, total = [float(v.replace(",", "")) for v in (values[1], totals[1])]
        if not 0 < amount <= total:
            continue
        yield dict(
            field="NONCURRENT_DEPOSITS",
            label="其他非流动资产中定期存款及大额存单",
            page=page,
            section="附注",
            excerpt=match[0],
            printed=values[1],
            scale=1,
            value=amount,
            total=total,
            column="current",
            comparison_printed=values[3],
            basis="stock",
            status="PENDING_REVIEW",
            paired=True,
        )


def trading_lines(text):
    """Use numbered consolidated notes, before parent-only investment schedules."""
    for title, label, key in (
        ("投资收益", "处置交易性金融资产取得的投资收益", "TRADE_DISPOSAL"),
        ("公允价值变动收益", "交易性金融资产", "TRADE_FAIR_VALUE"),
    ):
        match = re.search(
            r"(?m)^\s*\d{2}、\s*"
            + title
            + r"\s*\n.{0,130}?单位：元.{0,230}?^\s*("
            + label
            + r"\s+[^\n]+)",
            text,
            re.S,
        )
        if not match:
            continue
        line = match[1]
        amounts = AMOUNT.findall(line)
        if len(amounts) != 2:
            continue
        yield dict(
            field=key,
            label=label,
            page=text.count("\f", 0, match.start(1)) + 1,
            section="附注",
            excerpt=line,
            printed=amounts[0],
            scale=1,
            value=float(amounts[0].replace(",", "").replace("−", "-")),
            column="current",
            comparison_printed=amounts[1],
            basis="ytd",
            status="PENDING_REVIEW",
            paired=True,
        )


def fixed_income_lines(text):
    # Distinct balance-sheet buckets. A current maturity is already removed
    # from the long-term subtotal. Do not use the gross product balance.
    for page, body in enumerate(text.split("\f"), 1):
        if "人民币千元" not in body:
            continue
        if "合并及公司资产负债表" in body and re.search(
            r"合并\s+合并\s+公司\s+公司", body
        ):
            for line in body.splitlines():
                label = line.strip().split(" ")[0]
                if label not in (
                    "货币资金",
                    "资产总计",
                    "一年内到期的非流动资产",
                    "其他非流动资产",
                    "其他流动资产",
                ):
                    continue
                amounts = AMOUNT.findall(line)
                if len(amounts) != 4:
                    continue
                yield dict(
                    field=BALANCE[label],
                    label=label,
                    page=page,
                    section="资产负债表",
                    excerpt=line.strip(),
                    printed=amounts[0],
                    scale=1000,
                    value=float(amounts[0].replace(",", "")) * 1000,
                    column="current",
                    comparison_printed=amounts[1],
                    basis="stock",
                    status="PENDING_REVIEW",
                    paired=True,
                )
        for title, part, key in [
            ("其他非流动资产", r"小\s*计", "NONCURRENT_DEPOSITS"),
            (
                "一年内到期的非流动资产",
                "一年内到期的其他非流动资产",
                "MATURING_PRODUCTS",
            ),
            ("其他流动资产", "固定收益类产品", "CURRENT_PRODUCTS"),
        ]:
            match = re.search(
                r"\(\d+\)\s*" + title + r"\s*\n(.{1,900}?合\s*计[^\n]+)", body, re.S
            )
            if not match:
                continue
            block = match[1]
            if (
                key == "NONCURRENT_DEPOSITS"
                and "减：一年内到期的固定收益类产品" not in block
            ):
                continue
            line = next(
                (l for l in block.splitlines() if re.match(r"\s*" + part, l)), ""
            )
            vals = AMOUNT.findall(line)
            totals = AMOUNT.findall(block.splitlines()[-1])
            if len(vals) != 2 or len(totals) != 2:
                continue
            amount, total = [
                float(v.replace(",", "")) * 1000 for v in (vals[0], totals[0])
            ]
            if not 0 < amount <= total:
                continue
            if key == "MATURING_PRODUCTS" and not re.search(
                "减：一年内到期的固定收益类产品\\s+\\(" + re.escape(vals[0]) + r"\)",
                text,
            ):
                continue
            yield dict(
                field=key,
                label=title + "中固定收益类产品",
                page=page,
                section="附注",
                excerpt=block.strip(),
                printed=vals[0],
                scale=1000,
                value=amount,
                total=total,
                column="current",
                comparison_printed=vals[1],
                basis="stock",
                status="PENDING_REVIEW",
                paired=True,
            )


def parse(doc, blob):
    if b"%PDF-" not in blob[:1024]:
        raise ValueError("PDF header")
    body = subprocess.run(
        ["pdftotext", "-layout", "-", "-"],
        input=blob,
        capture_output=True,
        check=True,
        timeout=60,
    ).stdout.decode()
    if "报告摘要" in re.sub(r"\s", "", body.split("\f")[0]):
        raise ValueError("summary")
    if not body.strip():
        raise ValueError("no text")
    return dict(
        scope="合并报表及附注候选",
        frequency={"03": "Q1", "06": "H1", "09": "Q3", "12": "FY"}[doc["period"][5:7]],
        id=doc["id"],
        published=doc["date"][:10],
        url=doc["url"],
        version=doc["version"],
        sha256=hashlib.sha256(blob).hexdigest(),
        unit="CNY",
        items=list(fixed_income_lines(body))
        + list(trading_lines(body))
        + list(deposit_lines(body))
        + extract(body, doc["period"])
        + list(finance_lines(body, doc["period"])),
    )


def evidence(folder, symbol, period, cutoff, raw):
    """Return the latest visible revision. A new empty revision supersedes old amounts."""
    files = folder / symbol.split(":")[1] / period
    if not files.exists():
        return None
    docs = []
    for path in files.glob("*.json"):
        doc = json.loads(path.read_text())
        if doc["symbol"] != symbol or doc["period"] != period:
            raise ValueError(path)
        if (
            not doc.get("excluded")
            and doc["published"] <= cutoff[:10]
            and doc["retrieved"] <= cutoff
        ):
            docs.append(doc)
    if not docs:
        return None
    doc = max(docs, key=lambda a: (a["published"], a["id"]))
    for item in doc["items"]:
        k = item["field"]
        expected = raw.get(k)
        if k == "FA_IR_DEPR" and raw.get("OILGAS_BIOLOGY_DEPR") is not None:
            expected = raw["OILGAS_BIOLOGY_DEPR"]
            item["mapped_field"] = "OILGAS_BIOLOGY_DEPR"
        if k == "COMBINED_DA":
            expected = raw.get("FA_IR_DEPR")
        if k == "TRADE_FINASSET_NOTFVTPL" and expected is None:
            expected = raw.get("TRADE_FINASSET")
        if expected is not None and item["value"] is not None:
            item["status"] = (
                "MATCHED" if abs(expected - item["value"]) < 0.005 else "CONFLICT"
            )
    return doc
