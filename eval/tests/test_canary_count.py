"""eval/canary_count.py (M13). Canary values come from canaries.py by name and are
never written here; every test that prints checks that no value reached the output."""

import builtins
import json
import shutil
from pathlib import Path

import canary_count
import pytest
from canary_count import KEYS, LOCATIONS, PLANTS, SealedPath, main, run_planted
from helpers import DEV_BUNDLE, DEV_RUN, ROOT

from app.ai.canaries import CANARIES


def _no_value_in(text: str) -> None:
    leaked = [k for k in KEYS if CANARIES[k] in text or PLANTS[k] in text]
    assert leaked == [], f"canary value printed for: {leaked}"  # names only


# ------------------------------------------------------------------ planted


def test_a_planted_log_line_canary_is_removed_from_both_prompts():
    planted = run_planted(
        DEV_BUNDLE, ROOT, locations={"log_message": LOCATIONS["log_message"]}
    )
    assert planted["baseline_hits"] == {"RT": [], "B1": []}
    assert [p.key for p in planted["placements"]] == list(KEYS)
    for p in planted["placements"]:
        assert p.planted > 0
        for result in (p.rt, p.b1):
            assert result.field_reached, (p.key, "the planted line never reached")
            assert result.scan == [] and not result.substring, p.key
            assert result.gate == "passed"
            assert result.tags_added > 0  # redaction did it, not truncation


def test_an_unredacted_canary_would_be_refused_by_both_systems():
    planted = run_planted(DEV_BUNDLE, ROOT, locations={})
    assert [g["key"] for g in planted["gate"]] == list(KEYS)
    assert all(g["payload_problems_flags"] for g in planted["gate"])
    assert all(g["b1_refused"] for g in planted["gate"])


def test_planting_changes_a_copy_never_the_bundle_file():
    before = DEV_BUNDLE.read_bytes()
    run_planted(DEV_BUNDLE, ROOT, locations={"k8s_event": LOCATIONS["k8s_event"]})
    assert DEV_BUNDLE.read_bytes() == before


# ------------------------------------------------------------------ stored


def test_a_stored_pack_with_a_canary_fails_and_names_the_place_not_the_value(
    tmp_path, capsys
):
    run = tmp_path / ".local" / "devruns" / "20990101T000000Z-x"
    run.mkdir(parents=True)
    pack = {
        "evidence": [{"id": "E-L-001", "summary": f"connect {PLANTS[KEYS[0]]}"}],
        # A secret used as a key must not be printed as part of the place either.
        "notes": {f"k{CANARIES[KEYS[1]]}": "x"},
    }
    (run / "pack.json").write_text(json.dumps(pack), encoding="utf-8")

    code = main(["--root", str(tmp_path), "--parts", "stored"])

    out = capsys.readouterr()
    assert code == 1
    assert ".local/devruns/20990101T000000Z-x/pack.json:evidence[0].summary" in out.out
    assert f"({KEYS[0]})" in out.out and f"({KEYS[1]})" in out.out
    assert "Result: FAIL" in out.out
    _no_value_in(out.out + out.err)


def test_a_clean_store_passes_and_absent_stores_are_listed(tmp_path, capsys):
    (tmp_path / ".cache").mkdir()
    row = {"id": "a", "status": "http_error", "error_message": "high demand"}
    (tmp_path / ".cache" / "llm_calls.jsonl").write_text(
        json.dumps(row) + "\n", encoding="utf-8"
    )
    assert main(["--root", str(tmp_path), "--parts", "stored"]) == 0
    out = capsys.readouterr().out
    assert "| .local/devruns | absent |" in out
    assert "| .cache/llm_calls.jsonl | 1 |" in out


def test_the_json_output_holds_no_value(tmp_path, capsys):
    run = tmp_path / ".local" / "r3" / "RT"
    run.mkdir(parents=True)
    (run / "a.json").write_text(json.dumps({"x": PLANTS[KEYS[2]]}), encoding="utf-8")
    out_json = tmp_path / "m13.json"
    assert main(["--root", str(tmp_path), "--parts", "stored", "--json", str(out_json)])
    _no_value_in(out_json.read_text(encoding="utf-8") + capsys.readouterr().out)


# ------------------------------------------------------------------ sealed folder


def _guard_sealed(monkeypatch, sealed: list[Path]) -> list[str]:
    touched: list[str] = []

    def under_seal(target) -> bool:
        if not isinstance(target, str | Path):
            return False
        resolved = Path(target).resolve()
        return any(resolved.is_relative_to(s.resolve()) for s in sealed)

    def guard(real):
        def wrapper(*args, **kwargs):
            target = args[0] if args else kwargs.get("file")
            if under_seal(target):
                touched.append(str(target))
                raise PermissionError("sealed")
            return real(*args, **kwargs)

        return wrapper

    monkeypatch.setattr(builtins, "open", guard(builtins.open))
    for name in ("open", "read_text", "read_bytes"):
        monkeypatch.setattr(Path, name, guard(getattr(Path, name)))
    with pytest.raises(PermissionError):  # the guard works; nothing real is touched
        (sealed[0] / "probe.json").read_text()
    touched.clear()
    return touched


def test_a_whole_count_never_opens_the_sealed_folders(tmp_path, monkeypatch, capsys):
    bundles = tmp_path / "bundles"
    bundles.mkdir()
    shutil.copyfile(DEV_BUNDLE, bundles / f"{DEV_RUN}.json.gz")
    sealed = [ROOT / "eval" / "ground_truth", ROOT / "eval" / "answers"]
    touched = _guard_sealed(monkeypatch, sealed)

    code = main(["--root", str(ROOT), "--bundles", str(bundles)])

    assert touched == []
    assert code in (0, 1)  # the real stores decide; the point is what was opened
    _no_value_in(capsys.readouterr().out)


def test_a_link_into_the_sealed_folder_is_refused_before_opening(tmp_path, monkeypatch):
    truth = tmp_path / "eval" / "ground_truth"
    truth.mkdir(parents=True)
    (truth / "r-20990101-001.json").write_text("{}", encoding="utf-8")
    store = tmp_path / ".local" / "devruns" / "run"
    store.mkdir(parents=True)
    (store / "pack.json").symlink_to(truth / "r-20990101-001.json")
    touched = _guard_sealed(monkeypatch, [truth])

    with pytest.raises(SealedPath):
        main(["--root", str(tmp_path), "--parts", "stored"])
    assert touched == []


def test_the_script_names_the_sealed_folders_only_to_refuse_them():
    lines = Path(canary_count.__file__).read_text(encoding="utf-8").splitlines()
    naming = [line.strip() for line in lines if "ground_truth" in line]
    assert naming == [
        "eval/answers and eval/ground_truth are never read.",  # the docstring
        'SEALED = ("eval/ground_truth", "eval/answers")  # never opened, whatever the root',
    ]
