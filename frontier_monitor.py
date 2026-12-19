#!/usr/bin/env python3
"""
Frontier model monitor v2.
  1. Lists models per provider and diffs against the last snapshot (new/removed).
  2. Optional --probe: runs a small fixed test suite against the models you
     pick in probe_models.json and logs pass rate, latency and tokens over time.
  3. Alerts via Slack webhook and/or email on new models and probe regressions.

Keys (providers without a key are skipped):
  OPENAI_API_KEY ANTHROPIC_API_KEY GOOGLE_API_KEY XAI_API_KEY MISTRAL_API_KEY
  DEEPSEEK_API_KEY COHERE_API_KEY LLAMA_API_KEY DASHSCOPE_API_KEY MOONSHOT_API_KEY
Alerts (all optional):
  SLACK_WEBHOOK_URL
  SMTP_HOST SMTP_PORT(587) SMTP_USER SMTP_PASS ALERT_EMAIL_TO

Usage:
  python frontier_monitor.py            # model-list diff only (cheap, run daily)
  python frontier_monitor.py --probe    # also run the benchmark suite
  python frontier_monitor.py --no-alert # print/report only

Files (in ./data, override with MONITOR_DATA_DIR): snapshots.json (state),
probe_models.json (you edit), probe_log.jsonl (history), report.md (latest).
Keys may also live in a local .env file. Stdlib only.
"""
import json, os, smtplib, sys, time, urllib.error, urllib.request
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path

DATA = Path(os.environ.get("MONITOR_DATA_DIR", "data"))
STATE, REPORT = DATA / "snapshots.json", DATA / "report.md"
PROBE_CFG, PROBE_LOG = DATA / "probe_models.json", DATA / "probe_log.jsonl"
EVENTS = DATA / "events.jsonl"


def log_event(kind, provider, detail, alerted):
    """Append an issue/change event; the dashboard renders these as a timeline."""
    rec = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "kind": kind, "provider": provider, "detail": detail, "alerted": alerted}
    with EVENTS.open("a") as f:
        f.write(json.dumps(rec) + "\n")


def load_env(path=".env"):
    """Minimal .env loader (KEY=VALUE lines); real environment variables win."""
    p = Path(path)
    if not p.exists():
        return
    for line in p.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def diff_models(old, new):
    """Return (added, removed) sorted lists between two model-id collections."""
    return sorted(set(new) - set(old)), sorted(set(old) - set(new))


# ---------- model listing ----------
def bearer(k): return {"Authorization": f"Bearer {k}"}
def ids_data(j): return [m["id"] for m in j.get("data", [])]
def ids_google(j): return [m["name"].removeprefix("models/") for m in j.get("models", [])]
def ids_cohere(j): return [m["name"] for m in j.get("models", [])]

# name, env var, list url, headers, parser
PROVIDERS = [
    ("OpenAI", "OPENAI_API_KEY", "https://api.openai.com/v1/models", bearer, ids_data),
    ("Anthropic", "ANTHROPIC_API_KEY", "https://api.anthropic.com/v1/models?limit=1000",
     lambda k: {"x-api-key": k, "anthropic-version": "2023-06-01"}, ids_data),
    ("Google Gemini", "GOOGLE_API_KEY",
     "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000",
     lambda k: {"x-goog-api-key": k}, ids_google),
    ("xAI", "XAI_API_KEY", "https://api.x.ai/v1/models", bearer, ids_data),
    ("Mistral", "MISTRAL_API_KEY", "https://api.mistral.ai/v1/models", bearer, ids_data),
    ("DeepSeek", "DEEPSEEK_API_KEY", "https://api.deepseek.com/models", bearer, ids_data),
    ("Cohere", "COHERE_API_KEY", "https://api.cohere.com/v1/models?page_size=1000", bearer, ids_cohere),
    ("Meta Llama", "LLAMA_API_KEY", "https://api.llama.com/v1/models", bearer, ids_data),
    ("Alibaba Qwen", "DASHSCOPE_API_KEY",
     "https://dashscope-intl.aliyuncs.com/compatible-mode/v1/models", bearer, ids_data),
    ("Moonshot Kimi", "MOONSHOT_API_KEY", "https://api.moonshot.ai/v1/models", bearer, ids_data),
]
ENV = {p[0]: p[1] for p in PROVIDERS}


TRANSIENT = (429, 500, 502, 503, 504)


def http(url, headers=None, body=None, timeout=90, retries=3):
    """JSON request; retries transient failures (429/5xx/network) with backoff."""
    h = {"User-Agent": "frontier-monitor/2.0", **(headers or {})}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, data=data, headers=h)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            if e.code not in TRANSIENT or attempt == retries - 1:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt == retries - 1:
                raise
        time.sleep(2 * (attempt + 1))


def is_outage(e):
    """True for provider-side/network failures (not bad keys, bad model ids, or wrong answers)."""
    if isinstance(e, urllib.error.HTTPError):
        return e.code in TRANSIENT
    return isinstance(e, (urllib.error.URLError, TimeoutError, OSError))


# ---------- probes ----------
# (id, prompt, check(text) -> bool)
PROBES = [
    ("arith", "What is 17*23? Reply with just the number.", lambda t: "391" in t),
    ("exact", "Reply with exactly the single word: PONG", lambda t: t.strip().strip(".").upper() == "PONG"),
    ("reason", "A bat and a ball cost $1.10 in total. The bat costs $1.00 more than the ball. "
               "How many cents does the ball cost? Reply with just the number.",
     lambda t: t.strip().rstrip(".").replace("¢", "").strip() == "5"),
    ("json", 'Return only this JSON with no other text and no code fences: {"ok": true, "n": 3}',
     lambda t: _is_json(t, {"ok": True, "n": 3})),
]


def _is_json(t, want):
    try:
        t = t.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        return json.loads(t) == want
    except ValueError:
        return False


# OpenAI-compatible chat bases; token param differs for OpenAI
CHAT_BASE = {
    "OpenAI": "https://api.openai.com/v1", "xAI": "https://api.x.ai/v1",
    "Mistral": "https://api.mistral.ai/v1", "DeepSeek": "https://api.deepseek.com",
    "Meta Llama": "https://api.llama.com/compat/v1",
    "Alibaba Qwen": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
    "Moonshot Kimi": "https://api.moonshot.ai/v1",
}


def ask(provider, model, key, prompt):
    """Return (text, tokens_in, tokens_out)."""
    if provider == "Anthropic":
        j = http("https://api.anthropic.com/v1/messages",
                 {"x-api-key": key, "anthropic-version": "2023-06-01"},
                 {"model": model, "max_tokens": 1024, "messages": [{"role": "user", "content": prompt}]})
        text = "".join(b.get("text", "") for b in j.get("content", []))
        u = j.get("usage", {})
        return text, u.get("input_tokens"), u.get("output_tokens")
    if provider == "Google Gemini":
        j = http(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                 {"x-goog-api-key": key},
                 {"contents": [{"parts": [{"text": prompt}]}],
                  "generationConfig": {"maxOutputTokens": 1024}})
        parts = j["candidates"][0]["content"].get("parts", [])
        u = j.get("usageMetadata", {})
        return "".join(p.get("text", "") for p in parts), u.get("promptTokenCount"), u.get("candidatesTokenCount")
    if provider == "Cohere":
        j = http("https://api.cohere.com/v2/chat", bearer(key),
                 {"model": model, "messages": [{"role": "user", "content": prompt}]})
        text = "".join(c.get("text", "") for c in j["message"]["content"])
        u = j.get("usage", {}).get("tokens", {})
        return text, u.get("input_tokens"), u.get("output_tokens")
    # OpenAI-compatible
    tok_key = "max_completion_tokens" if provider == "OpenAI" else "max_tokens"
    j = http(f"{CHAT_BASE[provider]}/chat/completions", bearer(key),
             {"model": model, tok_key: 1024, "messages": [{"role": "user", "content": prompt}]})
    u = j.get("usage", {})
    return j["choices"][0]["message"].get("content") or "", u.get("prompt_tokens"), u.get("completion_tokens")


def run_probes(errors, outages):
    """Run suite on models in probe_models.json. Returns list of result dicts."""
    if not PROBE_CFG.exists():
        PROBE_CFG.write_text(json.dumps({p[0]: "" for p in PROVIDERS}, indent=2))
        print(f"Created {PROBE_CFG}: fill in one model id per provider, then re-run with --probe.")
        return []
    cfg = json.loads(PROBE_CFG.read_text())
    results = []
    for provider, model in cfg.items():
        key = os.environ.get(ENV.get(provider, ""))
        if not model or not key:
            continue
        passed, lat, tin, tout, fails, down = 0, [], 0, 0, [], []
        for pid, prompt, check in PROBES:
            t0 = time.time()
            try:
                text, a, b = ask(provider, model, key, prompt)
            except Exception as e:  # network/API errors count as failures
                errors.append(f"probe {provider}/{model}/{pid}: {e}")
                (down if is_outage(e) else fails).append(pid)
                continue
            lat.append(time.time() - t0)
            tin += a or 0
            tout += b or 0
            if check(text):
                passed += 1
            else:
                fails.append(pid)
        graded = len(PROBES) - len(down)
        if graded == 0:  # provider never answered: an outage, not a quality result
            outages.append(f"{provider}/{model}: no response after retries")
            continue
        results.append({
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "provider": provider, "model": model, "passed": passed, "total": graded, "unavailable": len(down),
            "avg_latency_s": round(sum(lat) / len(lat), 2) if lat else None,
            "tokens_in": tin, "tokens_out": tout, "failed": fails,
        })
    return results


def last_probe(provider, model):
    if not PROBE_LOG.exists():
        return None
    prev = None
    for line in PROBE_LOG.read_text().splitlines():
        r = json.loads(line)
        if r["provider"] == provider and r["model"] == model:
            prev = r
    return prev


# ---------- alerts ----------
def send_alerts(subject, body):
    hook = os.environ.get("SLACK_WEBHOOK_URL")
    if hook:
        try:
            http(hook, body={"text": f"*{subject}*\n{body}"})
        except Exception as e:
            print(f"Slack alert failed: {e}", file=sys.stderr)
    host, to = os.environ.get("SMTP_HOST"), os.environ.get("ALERT_EMAIL_TO")
    if host and to:
        try:
            msg = EmailMessage()
            msg["Subject"], msg["To"] = subject, to
            msg["From"] = os.environ.get("SMTP_USER", to)
            msg.set_content(body)
            with smtplib.SMTP(host, int(os.environ.get("SMTP_PORT", 587))) as s:
                s.starttls()
                if os.environ.get("SMTP_USER"):
                    s.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASS", ""))
                s.send_message(msg)
        except Exception as e:
            print(f"Email alert failed: {e}", file=sys.stderr)


# ---------- main ----------
def main():
    load_env()
    DATA.mkdir(parents=True, exist_ok=True)
    probe = "--probe" in sys.argv
    alert = "--no-alert" not in sys.argv
    old = json.loads(STATE.read_text()) if STATE.exists() else {}
    new_state, changes, errors, skipped = {}, [], [], []

    for name, env, url, hdr, parse in PROVIDERS:
        key = os.environ.get(env)
        if not key:
            skipped.append(f"{name} (set {env})")
            if name in old:
                new_state[name] = old[name]
            continue
        try:
            models = sorted(set(parse(http(url, hdr(key)))))
        except Exception as e:
            errors.append(f"{name}: {e}")
            if name in old:
                new_state[name] = old[name]
            continue
        new_state[name] = models
        if name in old:
            added, removed = diff_models(old[name], models)
            if added or removed:
                changes.append((name, added, removed))
    STATE.write_text(json.dumps(new_state, indent=2))

    probe_results, regressions, outages = [], [], []
    if probe:
        probe_results = run_probes(errors, outages)
        for r in probe_results:
            prev = last_probe(r["provider"], r["model"])
            if prev and r["passed"] / r["total"] < prev["passed"] / prev["total"]:
                regressions.append(f"{r['provider']}/{r['model']}: {prev['passed']}/{prev['total']} -> "
                                   f"{r['passed']}/{r['total']} (failed: {', '.join(r['failed'])})")
        if probe_results:
            with PROBE_LOG.open("a") as f:
                f.writelines(json.dumps(r) + "\n" for r in probe_results)

    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    L = [f"# Frontier model report ({now})", "", "## Model list changes"]
    if not old:
        L.append("First run: baseline snapshot saved.")
    elif not changes:
        L.append("No changes.")
    for name, added, removed in changes:
        L.append(f"### {name}")
        L += [f"- NEW: `{m}`" for m in added] + [f"- REMOVED: `{m}`" for m in removed]
    if probe_results:
        L += ["", "## Probe results", "| Provider | Model | Pass | Avg latency | Tokens in/out |", "|---|---|---|---|---|"]
        L += [f"| {r['provider']} | {r['model']} | {r['passed']}/{r['total']} | {r['avg_latency_s']}s | "
              f"{r['tokens_in']}/{r['tokens_out']} |" for r in probe_results]
    if regressions:
        L += ["", "## Regressions"] + [f"- {x}" for x in regressions]
    if outages:
        L += ["", "## Provider outages"] + [f"- {o}" for o in outages]
    if errors:
        L += ["", "## Errors"] + [f"- {e}" for e in errors]
    if skipped:
        L += ["", "## Skipped (no key)"] + [f"- {s}" for s in skipped]
    L += ["", "## Inventory"] + [f"- **{n}**: {len(m)} models" for n, m in new_state.items()]
    text = "\n".join(L) + "\n"
    REPORT.write_text(text)
    print(text)

    configured = bool(os.environ.get("SLACK_WEBHOOK_URL") or
                      (os.environ.get("SMTP_HOST") and os.environ.get("ALERT_EMAIL_TO")))
    al = alert and configured
    for name, added, removed in changes:
        for m in added:
            log_event("new_model", name, m, al)
        for m in removed:
            log_event("removed_model", name, m, al)
    for x in regressions:
        log_event("regression", x.split("/")[0], x, al)
    for o in outages:
        log_event("outage", o.split("/")[0], o, al)
    for e in errors:
        log_event("error", e.split(":")[0].replace("probe ", "").split("/")[0], e, False)

    if alert and (changes or regressions or outages):
        parts = []
        for name, added, removed in changes:
            if added:
                parts.append(f"{name} new: {', '.join(added)}")
            if removed:
                parts.append(f"{name} removed: {', '.join(removed)}")
        parts += [f"Regression: {x}" for x in regressions]
        parts += [f"Outage: {o}" for o in outages]
        send_alerts("Frontier model monitor: changes detected", "\n".join(parts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
