"""Reads the app settings once so the rest of the code never touches os.environ."""

import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class CityPulseSettings:
    """Values that come from the function app settings (or local.settings.json)."""

    cosmos_connection_string: str
    cosmos_database_name: str
    storage_connection_string: str
    translator_key: str
    translator_region: str
    vision_endpoint: str
    vision_key: str
    content_safety_endpoint: str
    content_safety_key: str
    title_languages: tuple = field(default=("fr", "es", "bn"))
    deployment_stage: str = "local"
    build_commit: str = "dev"
    data_prefix: str = ""

    @classmethod
    def from_environment(cls) -> "CityPulseSettings":
        """Builds the settings from environment variables.

        Missing AI keys are allowed, the matching feature just switches itself off.
        """
        configured_languages = os.environ.get("TITLE_LANGUAGES", "fr,es,bn")
        return cls(
            cosmos_connection_string=os.environ.get("COSMOS_CONN", ""),
            cosmos_database_name=os.environ.get("COSMOS_DB", "appdb"),
            storage_connection_string=os.environ.get("STORAGE_CONN", ""),
            translator_key=os.environ.get("TRANSLATOR_KEY", ""),
            translator_region=os.environ.get("TRANSLATOR_REGION", "switzerlandnorth"),
            vision_endpoint=os.environ.get("VISION_ENDPOINT", "").rstrip("/"),
            vision_key=os.environ.get("VISION_KEY", ""),
            content_safety_endpoint=os.environ.get("SAFETY_ENDPOINT", "").rstrip("/"),
            content_safety_key=os.environ.get("SAFETY_KEY", ""),
            title_languages=tuple(
                language.strip() for language in configured_languages.split(",") if language.strip()
            ),
            deployment_stage=os.environ.get("DEPLOYMENT_STAGE", "local"),
            build_commit=os.environ.get("BUILD_COMMIT", "dev"),
            # staging sets this to "stg-" so it never writes into production containers
            data_prefix=os.environ.get("DATA_PREFIX", ""),
        )
