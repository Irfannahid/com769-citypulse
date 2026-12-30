# CityPulse - metadata-only synthetic clips for the near-me evaluation
# writes into the staging containers only (stg-clips), no video or thumbnail files
# run in Cloud Shell after load_secrets: python3 scripts/seed_synthetic.py --target 2000

import argparse
import os
import random
import sys
import time

from azure.cosmos import CosmosClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from citypulse.cities import CITY_TABLE  # noqa: E402


def make_synthetic_clip(clip_number, picker):
    """One fake clip scattered within roughly 100 km of a city centre."""
    city_entry = picker.choice(CITY_TABLE)
    # +-1 degree is about 110 km north-south, a bit less east-west this far north
    latitude = round(city_entry.latitude + picker.uniform(-1.0, 1.0), 5)
    longitude = round(city_entry.longitude + picker.uniform(-1.0, 1.0), 5)
    return {
        "id": f"syn-{clip_number:05d}",
        "docType": "clip",
        "synthetic": True,
        "city": city_entry.slug,
        "cityName": city_entry.display_name,
        "title": f"Synthetic clip {clip_number} near {city_entry.display_name}",
        "titleTranslations": {},
        "location": {"type": "Point", "coordinates": [longitude, latitude]},
        "videoBlob": "",
        "thumbBlob": "",
        "creatorId": "synthetic",
        "creatorName": "load test",
        "credit": "",
        "tags": [],
        "moderation": {},
        "visible": True,
        "likeCount": picker.randint(0, 40),
        "commentCount": picker.randint(0, 8),
        "createdAt": "2026-12-30T12:00:00+00:00",
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", type=int, required=True, help="total synthetic clips wanted")
    parser.add_argument("--start", type=int, default=1, help="first clip number, to top up without rewriting")
    parser.add_argument("--container", default="stg-clips")
    parser.add_argument("--pause", type=float, default=0.01, help="seconds between writes, keeps RU/s low")
    arguments = parser.parse_args()

    # refuse the production container, the 13 real clips live there
    if not arguments.container.startswith("stg-"):
        sys.exit("only stg- containers are allowed for synthetic data")

    database_name = os.environ.get("COSMOS_DB", "appdb")
    clips_container = (
        CosmosClient.from_connection_string(os.environ["COSMOS_CONN"])
        .get_database_client(database_name)
        .get_container_client(arguments.container)
    )

    # same seed every time so clip n always lands in the same place, reruns just top up
    picker = random.Random(769)
    total_charge = 0.0
    started_at = time.perf_counter()
    for clip_number in range(1, arguments.target + 1):
        synthetic_clip = make_synthetic_clip(clip_number, picker)
        # still have to draw the earlier clips so the random sequence stays the same
        if clip_number < arguments.start:
            continue
        clips_container.upsert_item(synthetic_clip)
        total_charge += float(clips_container.client_connection.last_response_headers.get("x-ms-request-charge", 0))
        if clip_number % 250 == 0:
            print(f"{clip_number} written, {total_charge:.0f} RU so far")
        time.sleep(arguments.pause)

    elapsed_seconds = time.perf_counter() - started_at
    print(f"done: clips {arguments.start} to {arguments.target}, {total_charge:.0f} RU, {elapsed_seconds:.0f} s, "
          f"{total_charge / max(elapsed_seconds, 1):.0f} RU/s average")


if __name__ == "__main__":
    main()
