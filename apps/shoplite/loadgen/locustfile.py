"""Traffic for ShopLite, through the gateway. Self-contained: only the standard library and Locust.

    HOST=http://localhost:8101 locust -f locustfile.py --headless -u 20 -r 20 -t 60s

Each simulated user logs in once, then repeats: browse (2 of 3 tasks) or order (1 of 3).
A user does LOADGEN_TASK_RATE tasks per second (default 0.75), so 20 users make about 15
requests per second.

Environment:
    HOST               gateway base URL (default http://localhost:8101); --host overrides it
    LOADGEN_SEED       base seed (default 1234); user N draws from Random(seed + N)
    LOADGEN_TASK_RATE  tasks per second for each user (default 0.75)
"""

import itertools
import os
import random

from locust import HttpUser, constant_throughput, task

DEFAULT_HOST = "http://localhost:8101"
BASE_SEED = int(os.environ.get("LOADGEN_SEED", "1234"))
TASK_RATE = float(os.environ.get("LOADGEN_TASK_RATE", "0.75"))
# Seeded in the auth service.
USERNAMES = ("alice", "bob", "carol", "dave", "erin", "frank", "grace", "heidi", "ivan", "judy")

_user_index = itertools.count()


def rng_for(index: int, base_seed: int = BASE_SEED) -> random.Random:
    """The generator of user number `index`: the same on every run."""
    return random.Random(base_seed + index)


class ShopUser(HttpUser):
    host = os.environ.get("HOST") or DEFAULT_HOST
    wait_time = constant_throughput(TASK_RATE)

    def on_start(self) -> None:
        self.index = next(_user_index)
        self.rng = rng_for(self.index)
        self.username = USERNAMES[self.index % len(USERNAMES)]
        self.token = ""
        self.products: list[dict] = []
        self.login()
        self.load_products()

    def login(self) -> None:
        with self.client.post(
            "/api/login", json={"username": self.username}, catch_response=True
        ) as response:
            if response.status_code == 200:
                self.token = response.json()["token"]
            else:
                response.failure(f"login returned {response.status_code}")

    def load_products(self, category: str | None = None) -> None:
        with self.client.get(
            "/api/products",
            params={"category": category} if category else None,
            name="/api/products",
            catch_response=True,
        ) as response:
            if response.status_code == 200:
                found = response.json().get("products", [])
                if category is None and found:
                    self.products = found
            else:
                response.failure(f"products returned {response.status_code}")

    @task(2)
    def browse(self) -> None:
        categories = sorted({product["category"] for product in self.products})
        category = self.rng.choice(categories) if categories and self.rng.random() < 0.5 else None
        self.load_products(category)

    @task(1)
    def order(self) -> None:
        if not self.products:
            self.load_products()
            return
        if not self.token:
            self.login()
        body = {"sku": self.rng.choice(self.products)["sku"], "quantity": self.rng.randint(1, 3)}
        # Server errors are failures by themselves; 504 and 502 included.
        with self.client.post(
            "/api/orders",
            json=body,
            headers={"Authorization": f"Bearer {self.token}"},
            name="/api/orders",
            catch_response=True,
        ) as response:
            if response.status_code == 401:
                self.token = ""  # the auth service restarted; log in again next time
                response.failure("token rejected")
