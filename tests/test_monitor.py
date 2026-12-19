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
