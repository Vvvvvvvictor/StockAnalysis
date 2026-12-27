"""Business classification, model eligibility and display preference are independent."""


def classify(c, config):
    kind = c.get("type", c.get("business_type"))
    group = config["business_classes"].get(kind)
    recommended = config["recommendations"].get(group, [])
    return group, [
        *recommended,
        *config.get("additional_models", {}).get(c["symbol"], []),
    ]


def preference(c):
    priority = c["valuation_models"]
    return c.get("preferred_model", next(iter(priority), None))


def selection(c, models):
    preferred = preference(c)
    priority = c["valuation_models"]
    available = [
        m
        for m in dict.fromkeys([*priority, *sorted(models)])
        if m in models
        and models[m]["status"] == "REFERENCE_ONLY"
        and models[m]["cases"]
    ]
    alternatives = [m for m in available if m != "pe_ttm"]
    alternatives.sort(
        key=lambda m: (
            m not in priority,
            not models[m].get("recommended", False) if m not in priority else False,
        )
    )
    primary = (
        preferred
        if preferred in available
        else next(iter(alternatives or available), None)
    )
    chosen = models.get(primary, {})
    fallback = primary if primary != preferred else None
    reason = None
    if fallback:
        reason = chosen.get("fallback_reason") or (
            models[preferred].get("reason") if preferred else "未指定原模型"
        )
    return dict(
        preferred_model=preferred,
        model_priority=priority,
        available_models=available,
        fallback_model=fallback,
        fallback_reason=reason,
        primary=primary,
        grade=chosen.get("grade", "D"),
        rank_eligible=chosen.get("rank_eligible", False),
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
        group, recommended = classify(c, cfg["valuation_models"])
        order = c["valuation_models"]
        if (
            set(recommended) - registry.keys()
            or len(order) != len(set(order))
            or set(order) - registry.keys()
            or (preference(c) and preference(c) not in registry)
        ):
            raise ValueError(f"CONFIG_ERROR {c['symbol']} {group} {order}")
