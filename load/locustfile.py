# CityPulse load test, anonymous read traffic only (no uploads, no likes)
# baseline: locust -f load/locustfile.py --headless -u 20 -r 2 -t 3m --host https://<staging host> --csv load/results/base20
# NEAR_MODE=scan and TRENDING_MODE=live switch the read paths for the comparison runs

import os
import random

from locust import HttpUser, between, task

NEAR_MODE = os.environ.get("NEAR_MODE", "spatial")
TRENDING_MODE = os.environ.get("TRENDING_MODE", "readModel")

# a handful of the seeded cities, people mostly browse near where they are
BROWSING_SPOTS = [
    ("belfast", 54.5973, -5.9301),
    ("london", 51.5074, -0.1278),
    ("dublin", 53.3498, -6.2603),
    ("paris", 48.8566, 2.3522),
    ("berlin", 52.5200, 13.4050),
    ("warsaw", 52.2297, 21.0122),
]


class CityPulseViewer(HttpUser):
    """A signed-out viewer scrolling the feed and the near me list."""

    # think time between actions, roughly a person swiping
    wait_time = between(1, 3)

    def on_start(self):
        self.city_slug, self.latitude, self.longitude = random.choice(BROWSING_SPOTS)

    @task(4)
    def latest_feed(self):
        self.client.get("/api/feed", name="/api/feed")

    @task(3)
    def near_me(self):
        mode_part = "&mode=scan" if NEAR_MODE == "scan" else ""
        self.client.get(
            f"/api/near?lat={self.latitude}&lon={self.longitude}&radius=50000{mode_part}",
            name=f"/api/near [{NEAR_MODE}]",
        )

    @task(3)
    def trending(self):
        mode_part = "&mode=live" if TRENDING_MODE == "live" else ""
        self.client.get(f"/api/trending?city={self.city_slug}{mode_part}", name=f"/api/trending [{TRENDING_MODE}]")

    @task(1)
    def city_list(self):
        self.client.get("/api/cities", name="/api/cities")
