"""The locustfile is checked in a child process.

Importing locust patches the standard library (gevent), which would break the asyncio tests
that share this process. So this skips the way pytest.importorskip would, but without importing.
"""

import ast
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

if importlib.util.find_spec("locust") is None:
    pytest.skip("locust is not installed (dependency group: loadgen)", allow_module_level=True)

LOCUSTFILE = Path(__file__).resolve().parent.parent / "loadgen" / "locustfile.py"

PROBE = """
import importlib.util, json, sys
spec = importlib.util.spec_from_file_location("locustfile", sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

def draws(index):
    rng = module.rng_for(index)
    return [[rng.random(), rng.randint(1, 3)] for _ in range(20)]

print(json.dumps({
    "weights": {task.__name__: task.locust_task_weight for task in module.ShopUser.tasks},
    "host": module.ShopUser.host,
    "default_host": module.DEFAULT_HOST,
    "base_seed": module.BASE_SEED,
    "user_0": draws(0),
    "user_0_again": draws(0),
    "user_1": draws(1),
    "usernames": list(module.USERNAMES),
}))
"""


def probe(**env) -> dict:
    environment = {k: v for k, v in os.environ.items() if k not in ("HOST", "LOADGEN_SEED")}
    environment.update(env)
    done = subprocess.run(
        [sys.executable, "-c", PROBE, str(LOCUSTFILE)],
        env=environment, capture_output=True, text=True, timeout=60,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.splitlines()[-1])


def test_the_file_is_self_contained():
    imported = set()
    for node in ast.walk(ast.parse(LOCUSTFILE.read_text())):
        if isinstance(node, ast.Import):
            imported |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add((node.module or "").split(".")[0])
    assert imported <= set(sys.stdlib_module_names) | {"locust"}


def test_random_choices_are_seeded_per_user():
    first, second = probe(), probe()
    assert first["user_0"] == first["user_0_again"] == second["user_0"]
    assert first["user_0"] != first["user_1"]
    assert first["base_seed"] == 1234
    assert probe(LOADGEN_SEED="99")["user_0"] != first["user_0"]


def test_tasks_are_weighted_two_browse_to_one_order():
    assert probe()["weights"] == {"browse": 2, "order": 1}


def test_the_target_comes_from_the_environment_with_a_default():
    assert probe()["host"] == probe()["default_host"] == "http://localhost:8101"
    assert probe(HOST="http://gateway:8000")["host"] == "http://gateway:8000"


def test_usernames_are_the_seeded_ones():
    from shoplite.services.auth import USERS

    assert set(probe()["usernames"]) == set(USERS)
