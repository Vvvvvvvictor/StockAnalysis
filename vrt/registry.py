"""Business classification, model eligibility and display preference are independent."""


def classify(c, config):
    kind = c.get("type", c.get("business_type"))
    group = config["business_classes"].get(kind)
    eligible = config["applicability"].get(group, [])
    if not eligible:
        return group, []
    return group, [*eligible, *config.get("additional_models", {}).get(c["symbol"], [])]


def preference(c):
    priority = c["valuation_models"]
    return c.get("preferred_model", next(iter(priority), None))


def selection(c, models):
    preferred = preference(c)
    priority = c["valuation_models"]
    available = [
        m
        for m in dict.fromkeys([*priority, *sorted(models)])
        if m in models and models[m]["status"] == "REFERENCE_ONLY"
    ]
    return dict(
        preferred_model=preferred,
        model_priority=priority,
        available_models=available,
        fallback_model=next((m for m in available if m != preferred), None),
        primary=preferred
        if preferred in available and models[preferred].get("rank_eligible", True)
        else None,
    )


def validate_pool(cfg, registry):
    for symbol, event in cfg["valuation_models"].get("share_events", {}).items():
        if (
            event["published"] > event["effective"]
            or not event["source"].startswith("https://")
            or len(event["sha256"]) != 64
            or event["before"] + event["delta"] != event["after"]
        ):
            raise ValueError(f"CONFIG_ERROR share event {symbol}")
    for c in [*cfg["stocks"].values(), *cfg["candidates"].values()]:
        group, eligible = classify(c, cfg["valuation_models"])
        order = c["valuation_models"]
        if (
            not eligible
            or set(eligible) - registry.keys()
            or len(order) != len(set(order))
            or set(order) - set(eligible)
            or (preference(c) and preference(c) not in eligible)
        ):
            raise ValueError(f"CONFIG_ERROR {c['symbol']} {group} {order}")
