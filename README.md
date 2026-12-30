# CityPulse

City and travel clips on a map. Upload a short clip with a city, scroll a near me feed sorted by distance, explore pins on the map, and see what is trending in each city.

COM769 Scalable Advanced Software Solutions, coursework 2, Ulster University. Md Irfan.

## Architecture in short

- **Style:** CQRS with an event-driven read model.
- **Compute:** one Python 3.12 Azure Functions app on Flex Consumption per stage (staging and production), maximum 10 instances each. It serves the HTML, the `/api` routes and the change feed projector.
- **Write side:** `POST /api/upload-url` (valet key SAS), the browser PUTs the clip and a captured thumbnail straight to Blob storage, then `POST /api/clips` stores a Cosmos document with a GeoJSON `location`.
- **Read side:** a Cosmos DB change feed trigger on `clips` rebuilds one `cityTrending` document per city. `GET /api/trending?city=` is a single point read.
- **Near me:** `GET /api/near?lat=&lon=` filters with `ST_DISTANCE` on a spatially indexed container (`mode=scan` is kept for comparison).
- **AI (F0):** Translator for titles (fr, es, bn), Vision tags and Content Safety on the thumbnail.
- **Sign-in:** Functions built-in authentication (Easy Auth) with GitHub. Google was planned, but the Google account available on the shared PC was not the student's own, so the GitHub fallback from the plan is used.
- **Data:** Cosmos DB free tier (1,000 RU/s shared by the `appdb` database), Blob storage (`videos`, `thumbs`). Staging uses its own `stg-` containers and lease container (app setting `DATA_PREFIX`), so a staging test never touches production data or steals production's change feed leases.
- **CI/CD:** GitHub Actions, tests on every push, pull request and nightly, then staging, a smoke test, manual approval (GitHub environment), then production. Azure login uses OIDC with a user-assigned managed identity, so no secrets are stored.

## Run the tests

```bash
pip install -r requirements-dev.txt
pytest
```

## Content credits

Seed clips come from Pexels (https://www.pexels.com/license/), each credited in the clip. Map tiles and data from OpenStreetMap contributors.
