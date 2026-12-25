"""The dev-run CLI with a fake Gemini transport. Offline; no database."""

import json

import pytest

from app.ai import devrun
from app.ai.gemini_client import GeminiClient
from app.ai.llm_config import GeminiSettings
from app.ai.llm_policy import RateLimiter
from app.ai.prompting import CONTENTS_PREFIX
from app.ai.tests.test_investigator import FLASH, LITE, FakeTransport

BUNDLE = "r-20261204-001"


@pytest.fixture
def gemini(monkeypatch, tmp_path):
    def install(*script, **options) -> FakeTransport:
        transport = FakeTransport(*script, **options)
        config = GeminiSettings(
            api_key="test",
            model_investigate=FLASH,
            model_light=LITE,
            call_log_path=tmp_path / "calls.jsonl",
        )
        monkeypatch.setattr(devrun, "_load_settings", lambda: config)
        monkeypatch.setattr(
            devrun,
            "_make_client",
            lambda s, **kw: GeminiClient(
                s,
                transport=transport,
                rate_limiter=RateLimiter(),
                sleep=lambda _s: None,
                **kw,
            ),
        )
        return transport

    return install


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def table_rows(markdown: str) -> list[str]:
    table = markdown.split("## Hypotheses")[0]
    return [line for line in table.splitlines() if line.startswith("| ")][1:]


def test_only_dev_runs_and_nothing_is_opened(monkeypatch, tmp_path):
    def never(path):
        raise AssertionError("a refused bundle must not be opened")

    monkeypatch.setattr(devrun.BundleTelemetrySource, "from_file", never)
    sealed = ("r-20261223-002", "r-20261224-001", "r-20261225-001")
    for bundle in ("r-20261204-002", "../r-20261204-001", "", *sealed):
        with pytest.raises(devrun.DevRunError, match="not a dev run"):
            devrun.run(bundle, out_root=tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_the_dev_runs_are_the_practice_runs():
    assert len(devrun.DEV_RUNS) == len(set(devrun.DEV_RUNS)) == 13
    assert BUNDLE in devrun.DEV_RUNS
    assert all("r-20261204" <= r[:10] <= "r-20261207" for r in devrun.DEV_RUNS)


@pytest.mark.parametrize("bundle", ["r-20261206-004", "r-20261206-008"])
def test_a_run_whose_alerts_had_ended_at_capture_is_built(bundle):
    pack = devrun.build(bundle)[0]
    assert pack.pack["incident"]["alerts"]


def test_no_gemini_writes_the_pack_and_meta_only(tmp_path, monkeypatch):
    def never():
        raise AssertionError("no settings, no key")

    monkeypatch.setattr(devrun, "_load_settings", never)
    out = devrun.run(BUNDLE, no_gemini=True, out_root=tmp_path)
    assert sorted(p.name for p in out.iterdir()) == ["pack.json", "prompt_meta.json"]
    assert out.name.endswith(f"-{devrun.PROMPT_VERSION}-none")
    assert read(out / "pack.json")["incident"]["id"] == "INC-0001"
    assert devrun.read_ledger(tmp_path) == {"light": 0, "investigate": 0}


def test_run_writes_all_outputs(gemini, tmp_path):
    transport = gemini(invented="E-L-999")
    out = devrun.run(BUNDLE, out_root=tmp_path)
    assert sorted(p.name for p in out.iterdir()) == [
        "citations.md",
        "pack.json",
        "prompt_meta.json",
        "response.json",
        "verified.json",
    ]
    (request,) = transport.requests
    assert request.contents == CONTENTS_PREFIX + (out / "pack.json").read_text()
    meta = read(out / "prompt_meta.json")
    assert (meta["model"], meta["attempts"]) == (LITE, 1)
    assert len(meta["system_sha256"]) == len(meta["rendered_sha256"]) == 64
    call = meta["calls"][0]
    assert (call["input_tokens"], call["output_tokens"]) == (5000, 700)
    assert read(out / "verified.json")["hallucinated_dropped"] == 1

    answer = read(out / "response.json")
    cited = sum(
        len(h.get("supporting_evidence", []))
        + len(h.get("contradicting_evidence", []))
        + len(h.get("related_change_ids", []))
        for h in answer["hypotheses"]
    )
    added = sum(
        c["source"] == "verifier"
        for h in read(out / "verified.json")["hypotheses"]
        for c in h["citations"]
    )
    markdown = (out / "citations.md").read_text()
    rows = table_rows(markdown)
    in_text = [r for r in rows if "| in " in r]
    assert len(rows) == cited + added + len(in_text)  # no row skipped
    assert devrun.REVIEW_COLUMN in markdown
    invented = next(r for r in rows if "E-L-999" in r)
    assert "| no |" in invented and "dropped (hallucinated)" in invented
    assert devrun.read_ledger(tmp_path) == {"light": 1, "investigate": 0}


@pytest.mark.parametrize("failure", [503, 429, "bad"])
def test_a_run_sends_at_most_one_request(gemini, tmp_path, failure):
    transport = gemini(failure, "ok")
    out = devrun.run(BUNDLE, role="investigate", out_root=tmp_path)
    assert len(transport.requests) == 1
    assert "error" in read(out / "response.json")
    assert not (out / "citations.md").exists()
    assert devrun.read_ledger(tmp_path)["investigate"] == 1


def test_the_ledger_stops_further_calls(gemini, tmp_path):
    transport = gemini()
    devrun.run(BUNDLE, role="investigate", out_root=tmp_path)
    with pytest.raises(devrun.DevRunError, match="limit reached"):
        devrun.run(BUNDLE, role="investigate", out_root=tmp_path)
    assert len(transport.requests) == 1


def test_a_test_environment_never_reaches_the_real_client(monkeypatch, tmp_path):
    monkeypatch.setenv("RT_ENV", "test")
    with pytest.raises(devrun.DevRunError, match="RT_ENV=test"):
        devrun.run(BUNDLE, out_root=tmp_path)


def test_ids_in_prose_get_their_own_rows(gemini, tmp_path):
    gemini()
    out = devrun.run(BUNDLE, out_root=tmp_path)
    pack, rca, scoring_start = devrun.build(BUNDLE)
    answer = devrun.InvestigationResult.model_validate(read(out / "response.json"))
    listed = {c.evidence_id for h in answer.hypotheses for c in h.supporting_evidence}
    other = next(e["id"] for e in pack.pack["evidence"] if e["id"] not in listed)
    first = answer.hypotheses[0]
    first.mechanism = f"seen [{other}] and [E-L-998] [{other}]"
    verified = devrun.verifier.verify(answer, pack, rca, scoring_start=scoring_start)
    rows = devrun.citation_rows(answer, verified, pack.pack, scoring_start)
    text = [r for r in rows if r["role"] == "in mechanism text"]
    assert [(r["evidence_id"], r["status"]) for r in text] == [
        (other, "text only, not in a citation list"),
        ("E-L-998", "removed from text (hallucinated)"),
    ]


def test_descriptions_are_capped():
    item = {"type": "log_cluster", "summary": "x" * 300}
    assert len(devrun.describe(item)) == devrun.ITEM_CHARS
