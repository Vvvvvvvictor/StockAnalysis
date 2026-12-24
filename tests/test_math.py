import pytest

from vrt.models import calculate, metrics, reverse, scan

P = dict(
    fcfe=10,
    fcff=10,
    shares=2,
    g=0,
    growth=0,
    wacc=0.1,
    ke=0.1,
    minority=2,
    non_operating=4,
    net_debt=12,
)


def test_cash():
    assert calculate("fcff", P)["value"] == pytest.approx(45)
    assert calculate("fcfe", P)["value"] == pytest.approx(50)
    assert (
        calculate("ddm", dict(P, ddm=2, parent_verified=True, stages=[]))["value"] == 20
    )
    assert reverse("fcfe", P, 50) == pytest.approx(0)
    assert reverse("fcfe", P, 50000) == "NO_SOLUTION"
    assert calculate("fcfe", dict(P, growth=-0.1))["value"] < 50
    assert calculate("fcfe", dict(P, shares=4))["value"] == pytest.approx(25)


def test_relative():
    assert calculate("forward_pe", dict(eps=2, growth=0.1, pe=10))["value"] == 22
    assert calculate("normalized_pe", dict(cycle_eps=2, pe=10))["value"] == 20
    assert calculate("pb_roe", dict(P, bps=10, roe=0.15))["value"] == pytest.approx(15)
    assert (
        calculate(
            "sotp",
            dict(
                P,
                parts=[dict(stake=0.5, equity=100, source="fixture")],
                discount=0.2,
                assets=10,
                debt=8,
            ),
        )["value"]
        == 20
    )
    assert scan("forward_pe", dict(pe=10), "forward_eps", [1, 2])["values"] == [
        [10, 20]
    ]


@pytest.mark.parametrize(
    "m,v",
    [
        ("fcff", dict(g=0.1)),
        ("fcfe", dict(shares=None)),
        ("fcfe", dict(fcfe=-1)),
        ("ddm", dict(ddm=0, parent_verified=True)),
        ("forward_pe", dict(eps=-1, pe=2)),
        ("forward_pe", dict(eps=0, pe=2)),
    ],
)
def test_invalid(m, v):
    with pytest.raises(ValueError):
        calculate(m, {**P, **v})


def test_fcf():
    a = dict(
        period="2024-12-31",
        published="2025-04-20",
        NETCASH_OPERATE=100,
        CONSTRUCT_LONG_ASSET=40,
    )
    assert (
        metrics(
            dict(
                financial_ratios=[],
                balance_sheets=[],
                income_statements=[],
                cash_flow_statements=[a],
            )
        )[0]["fcf"]
        == 60
    )
