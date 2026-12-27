"""Version 1's report, scored again, comes out as it did before v2 existed.

golden/ was written by the scorer and the report as they were at 78f6020, from the
made-up set in synthetic.py. Only the two dates of writing are masked. If this fails, a
change altered version 1's report: fix the change, do not rewrite the files.
"""

import json
import re
from pathlib import Path

import report
import score
import synthetic as syn
from helpers import ROOT

GOLDEN = Path(__file__).parent / "golden"
OUT = ROOT / "eval" / "reports" / "2099-01-01"  # never written: links are relative


def test_the_report_and_the_results_are_the_same(tmp_path):
    world = syn.build(tmp_path)
    # As the repository's own runs.yaml: v2 is there and plays no part.
    with world.runs_file.open("a", encoding="utf-8") as fh:
        fh.write("v2:\n  - r-20990201-001\n")
    scores = score.score_all(world.answers, world.truth, **world.kwargs())
    text = re.sub(
        r"\| Report date \| [\d-]+ \|",
        "| Report date | DATE |",
        report.render(scores, OUT),
    )
    assert text == (GOLDEN / "v1_report.md").read_text(encoding="utf-8")
    data = json.dumps(report.results(scores) | {"generated_at": "TIME"}, indent=2)
    assert data + "\n" == (GOLDEN / "v1_results.json").read_text(encoding="utf-8")
