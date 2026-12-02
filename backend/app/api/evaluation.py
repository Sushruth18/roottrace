"""Evaluation results: scores only, never ground truth.

GET  /api/eval/runs
    Builds: MS, date not given.
GET  /api/eval/results?system=&scenario=
    Builds: MS, date not given.
POST /api/eval/import
    Builds: MS with TG, date not given.
"""

from fastapi import APIRouter

router = APIRouter(tags=["eval"])
