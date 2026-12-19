import json, os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import frontier_monitor as fm


def test_diff_models():
    assert fm.diff_models(["a", "b"], ["b", "c"]) == (["c"], ["a"])
    assert fm.diff_models([], []) == ([], [])


def test_parsers():
    assert fm.ids_data({"data": [{"id": "x"}, {"id": "y"}]}) == ["x", "y"]
    assert fm.ids_google({"models": [{"name": "models/gem-1"}]}) == ["gem-1"]
    assert fm.ids_cohere({"models": [{"name": "c-1"}]}) == ["c-1"]
    assert fm.ids_data({}) == []


def test_probe_checks():
    checks = {pid: chk for pid, _, chk in fm.PROBES}
    assert checks["arith"]("The answer is 391")
    assert not checks["arith"]("392")
    assert checks["exact"]("PONG.")
    assert not checks["exact"]("PONG PONG")
    assert checks["reason"]("5")
    assert checks["reason"]("5¢")
    assert not checks["reason"]("10")
    assert checks["json"]('```json\n{"ok": true, "n": 3}\n```')
    assert not checks["json"]("sure! {\"ok\": true, \"n\": 3}")


def test_load_env_does_not_override(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text('# comment\nFM_TEST_A=1\nFM_TEST_B="two"\nFM_TEST_C=real\n')
    monkeypatch.setenv("FM_TEST_C", "from-shell")
    for k in ("FM_TEST_A", "FM_TEST_B"):
        monkeypatch.delenv(k, raising=False)
    fm.load_env(str(env))
    assert os.environ["FM_TEST_A"] == "1"
    assert os.environ["FM_TEST_B"] == "two"
    assert os.environ["FM_TEST_C"] == "from-shell"


def test_end_to_end_with_mocked_http(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(fm, "DATA", tmp_path)
    monkeypatch.setattr(fm, "STATE", tmp_path / "snapshots.json")
    monkeypatch.setattr(fm, "REPORT", tmp_path / "report.md")
    monkeypatch.setattr(fm, "PROBE_CFG", tmp_path / "probe_models.json")
    monkeypatch.setattr(fm, "PROBE_LOG", tmp_path / "probe_log.jsonl")
    monkeypatch.setattr(fm, "EVENTS", tmp_path / "events.jsonl")
    monkeypatch.setattr(sys, "argv", ["x", "--no-alert"])
    for _, env, *_ in fm.PROVIDERS:
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "k")

    models = [{"id": "m1"}]
    monkeypatch.setattr(fm, "http", lambda *a, **k: {"data": models})
    fm.main()  # baseline
    assert json.loads((tmp_path / "snapshots.json").read_text())["OpenAI"] == ["m1"]

    models.append({"id": "m2"})
    fm.main()
    assert "NEW: `m2`" in (tmp_path / "report.md").read_text()
    events = [json.loads(l) for l in (tmp_path / "events.jsonl").read_text().splitlines()]
    assert events[-1]["kind"] == "new_model" and events[-1]["detail"] == "m2"


def test_provider_failure_keeps_previous_snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(fm, "DATA", tmp_path)
    monkeypatch.setattr(fm, "STATE", tmp_path / "snapshots.json")
    monkeypatch.setattr(fm, "REPORT", tmp_path / "report.md")
    monkeypatch.setattr(fm, "EVENTS", tmp_path / "events.jsonl")
    monkeypatch.setattr(sys, "argv", ["x", "--no-alert"])
    (tmp_path / "snapshots.json").write_text(json.dumps({"OpenAI": ["m1"]}))
    for _, env, *_ in fm.PROVIDERS:
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "k")

    def boom(*a, **k):
        raise OSError("down")
    monkeypatch.setattr(fm, "http", boom)
    fm.main()
    assert json.loads((tmp_path / "snapshots.json").read_text())["OpenAI"] == ["m1"]
    assert "Errors" in (tmp_path / "report.md").read_text()


def test_dashboard_builds_and_escapes(tmp_path):
    import build_dashboard as bd
    (tmp_path / "snapshots.json").write_text(json.dumps({"OpenAI": ["a", "b"]}))
    (tmp_path / "events.jsonl").write_text(json.dumps(
        {"ts": "2026-01-01T00:00:00+00:00", "kind": "error", "provider": "X",
         "detail": "</script><b>", "alerted": False}) + "\n")
    out = bd.build(tmp_path, tmp_path / "docs" / "index.html")
    html = out.read_text()
    assert "Frontier Model Monitor" in html and '"OpenAI": 2' in html
    assert "</script><b>" not in html  # embedded data cannot break out of the script tag


def _err(code):
    import urllib.error
    return urllib.error.HTTPError("http://x", code, "err", {}, None)


def test_http_retries_transient_then_succeeds(monkeypatch):
    calls = {"n": 0}

    class Resp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b'{"ok": 1}'

    def fake_urlopen(req, timeout=0):
        calls["n"] += 1
        if calls["n"] < 3:
            raise _err(503)
        return Resp()
    monkeypatch.setattr(fm.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(fm.time, "sleep", lambda s: None)
    assert fm.http("http://x") == {"ok": 1} and calls["n"] == 3


def test_http_does_not_retry_auth_errors(monkeypatch):
    calls = {"n": 0}

    def fake_urlopen(req, timeout=0):
        calls["n"] += 1
        raise _err(401)
    monkeypatch.setattr(fm.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(fm.time, "sleep", lambda s: None)
    try:
        fm.http("http://x")
        assert False
    except Exception as e:
        assert e.code == 401 and calls["n"] == 1


def test_outage_vs_failure_classification():
    assert fm.is_outage(_err(503)) and fm.is_outage(_err(429))
    assert not fm.is_outage(_err(401)) and not fm.is_outage(_err(404))


def test_total_outage_is_not_a_regression(tmp_path, monkeypatch):
    for n in ("DATA", "STATE", "REPORT"):
        monkeypatch.setattr(fm, n, tmp_path / ("x" if n == "DATA" else n.lower()))
    monkeypatch.setattr(fm, "DATA", tmp_path)
    monkeypatch.setattr(fm, "PROBE_CFG", tmp_path / "probe_models.json")
    monkeypatch.setattr(fm, "PROBE_LOG", tmp_path / "probe_log.jsonl")
    monkeypatch.setattr(fm, "EVENTS", tmp_path / "events.jsonl")
    monkeypatch.setattr(fm, "STATE", tmp_path / "snapshots.json")
    monkeypatch.setattr(fm, "REPORT", tmp_path / "report.md")
    (tmp_path / "probe_models.json").write_text(json.dumps({"OpenAI": "m"}))
    (tmp_path / "probe_log.jsonl").write_text(json.dumps(
        {"provider": "OpenAI", "model": "m", "passed": 4, "total": 4}) + "\n")
    monkeypatch.setattr(sys, "argv", ["x", "--probe", "--no-alert"])
    for _, env, *_ in fm.PROVIDERS:
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setattr(fm, "http", lambda *a, **k: {"data": [{"id": "m"}]})

    def down(*a, **k):
        raise _err(503)
    monkeypatch.setattr(fm, "ask", down)
    fm.main()
    kinds = [json.loads(l)["kind"] for l in (tmp_path / "events.jsonl").read_text().splitlines()]
    assert "outage" in kinds and "regression" not in kinds
    assert "Provider outages" in (tmp_path / "report.md").read_text()
