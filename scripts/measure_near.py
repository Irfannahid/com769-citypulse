# CityPulse - repeat the near-me and trending calls and report medians
# python3 scripts/measure_near.py https://func-citypulse-stg-q4mz.azurewebsites.net --repeats 15

import argparse
import json
import statistics
import time
import urllib.request

# Belfast city centre, 50 km is a realistic "near me" radius
NEAR_QUERY = "lat=54.5973&lon=-5.9301&radius=50000"


def timed_get(full_url):
    started_at = time.perf_counter()
    with urllib.request.urlopen(full_url, timeout=60) as response:
        body = json.loads(response.read())
        request_units = float(response.headers.get("x-citypulse-ru", "nan"))
        server_ms = float(response.headers.get("x-citypulse-ms", "nan"))
    client_ms = (time.perf_counter() - started_at) * 1000
    return request_units, server_ms, client_ms, len(body.get("clips", body.get("topClips", [])))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("base_url")
    parser.add_argument("--repeats", type=int, default=15)
    parser.add_argument("--label", default="")
    arguments = parser.parse_args()

    paths = {
        "near spatial": f"/api/near?{NEAR_QUERY}",
        "near filter": f"/api/near?{NEAR_QUERY}&mode=filter",
        "near scan": f"/api/near?{NEAR_QUERY}&mode=scan",
        "trending readModel": "/api/trending?city=belfast",
        "trending live": "/api/trending?city=belfast&mode=live",
    }
    for path_label, path in paths.items():
        # first call is thrown away, it can include a cold start
        timed_get(arguments.base_url + path)
        samples = [timed_get(arguments.base_url + path) for _ in range(arguments.repeats)]
        print(json.dumps({
            "label": arguments.label,
            "path": path_label,
            "results": samples[0][3],
            "ru_median": statistics.median(s[0] for s in samples),
            "server_ms_median": round(statistics.median(s[1] for s in samples), 1),
            "client_ms_median": round(statistics.median(s[2] for s in samples), 1),
            "client_ms_max": round(max(s[2] for s in samples), 1),
        }))


if __name__ == "__main__":
    main()
