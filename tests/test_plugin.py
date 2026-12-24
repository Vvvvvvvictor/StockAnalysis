import pytest

from plugins.llm import service
from vrt.store import ROOT, configure


@pytest.mark.parametrize("p", ["openai", "openai_compatible", "anthropic", "gemini"])
def test_adapter(monkeypatch, p, tmp_path):
    app = configure(ROOT / "config")["app"]
    app["llm"].update(
        enabled=True, provider=p, api_base_url="https://example.org", model="fixture"
    )
    monkeypatch.setenv("VRT_LLM_API_KEY", "test-only")
    calls = []

    class Result:
        def raise_for_status(self):
            pass

        def json(self):
            return dict(
                choices=[dict(message=dict(content="ok"))],
                content=[dict(type="text", text="ok")],
                candidates=[dict(content=dict(parts=[dict(text="ok")]))],
            )

    def post(url, **kw):
        calls.append(url)
        assert "test-only" not in str(kw["json"])
        return Result()

    monkeypatch.setattr(service.requests, "post", post)
    x = dict(
        company=dict(symbol="TEST", name="test"),
        generated_at="test",
        snapshot_id="test",
        sources=[],
    )
    for _ in range(2):
        assert service.research(app, tmp_path, x)["analysis"] == "ok"
    assert len(calls) == 1
