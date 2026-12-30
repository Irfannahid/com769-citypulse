"""Calls to the three F0 AI services. Each one degrades quietly so an upload never fails because of them."""

import base64
import logging

import requests

logger = logging.getLogger(__name__)

TRANSLATOR_URL = "https://api.cognitive.microsofttranslator.com/translate"
REQUEST_TIMEOUT_SECONDS = 8
# Content Safety severities come back as 0, 2, 4 or 6. 4 and above is hidden from the feed
UNSAFE_SEVERITY_THRESHOLD = 4
MAX_VISION_TAGS = 6


class TitleTranslator:
    """Translates a clip title once, when it is saved, so reads never pay for it."""

    def __init__(self, translator_key: str, translator_region: str, target_languages):
        self.translator_key = translator_key
        self.translator_region = translator_region
        self.target_languages = tuple(target_languages)

    def translate(self, title_text: str) -> dict:
        if not self.translator_key or not title_text or not self.target_languages:
            return {}
        query_parameters = [("api-version", "3.0")] + [("to", language) for language in self.target_languages]
        request_headers = {
            "Ocp-Apim-Subscription-Key": self.translator_key,
            "Ocp-Apim-Subscription-Region": self.translator_region,
            "Content-Type": "application/json",
        }
        try:
            response = requests.post(
                TRANSLATOR_URL, params=query_parameters, headers=request_headers,
                json=[{"text": title_text}], timeout=REQUEST_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
            translation_items = response.json()[0]["translations"]
        except (requests.RequestException, KeyError, IndexError, ValueError) as translation_error:
            logger.warning("title translation skipped: %s", translation_error)
            return {}
        return {item["to"]: item["text"] for item in translation_items}


def is_unsafe(category_severities: dict) -> bool:
    return any(severity >= UNSAFE_SEVERITY_THRESHOLD for severity in category_severities.values())


class ThumbnailInspector:
    """Vision tags plus Content Safety on the one frame the browser captured."""

    def __init__(self, vision_endpoint, vision_key, content_safety_endpoint, content_safety_key):
        self.vision_endpoint = vision_endpoint
        self.vision_key = vision_key
        self.content_safety_endpoint = content_safety_endpoint
        self.content_safety_key = content_safety_key

    def suggest_tags(self, thumbnail_bytes: bytes) -> list:
        if not self.vision_key or not thumbnail_bytes:
            return []
        # v3.2 analyse is offered in every region, Image Analysis 4.0 is not
        analyse_url = f"{self.vision_endpoint}/vision/v3.2/analyze"
        try:
            response = requests.post(
                analyse_url,
                params={"visualFeatures": "Tags"},
                headers={"Ocp-Apim-Subscription-Key": self.vision_key, "Content-Type": "application/octet-stream"},
                data=thumbnail_bytes,
                timeout=REQUEST_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
            vision_tags = response.json().get("tags", [])
        except (requests.RequestException, ValueError) as vision_error:
            logger.warning("vision tags skipped: %s", vision_error)
            return []
        confident_tags = [tag["name"] for tag in vision_tags if tag.get("confidence", 0) >= 0.7]
        return confident_tags[:MAX_VISION_TAGS]

    def check_safety(self, thumbnail_bytes: bytes) -> dict:
        """Returns severities per category plus a checked flag (False when the service was skipped)."""
        if not self.content_safety_key or not thumbnail_bytes:
            return {"checked": False, "severities": {}}
        safety_url = f"{self.content_safety_endpoint}/contentsafety/image:analyze"
        request_body = {"image": {"content": base64.b64encode(thumbnail_bytes).decode("ascii")}}
        try:
            response = requests.post(
                safety_url,
                params={"api-version": "2024-09-01"},
                headers={"Ocp-Apim-Subscription-Key": self.content_safety_key, "Content-Type": "application/json"},
                json=request_body,
                timeout=REQUEST_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
            category_results = response.json().get("categoriesAnalysis", [])
        except (requests.RequestException, ValueError) as safety_error:
            logger.warning("content safety skipped: %s", safety_error)
            return {"checked": False, "severities": {}}
        category_severities = {result["category"]: result.get("severity", 0) for result in category_results}
        return {"checked": True, "severities": category_severities}
