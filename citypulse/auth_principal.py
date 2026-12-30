"""Reads the signed-in user from the headers that built-in authentication (Easy Auth) adds."""

import base64
import binascii
import json
from dataclasses import dataclass


@dataclass(frozen=True)
class SignedInUser:
    user_id: str
    display_name: str
    identity_provider: str


def _claim_value(principal_claims, *claim_types):
    for claim_type in claim_types:
        for claim in principal_claims:
            if claim.get("typ") == claim_type and claim.get("val"):
                return claim["val"]
    return ""


def read_signed_in_user(request_headers) -> "SignedInUser | None":
    """Decodes x-ms-client-principal. Returns None for anonymous requests.

    The token store sits on local disk and Flex starts fresh instances, so
    /.auth/me is unreliable there. The header is sent on every request instead.
    """
    encoded_principal = request_headers.get("x-ms-client-principal")
    if not encoded_principal:
        return None
    try:
        principal = json.loads(base64.b64decode(encoded_principal))
    except (binascii.Error, ValueError):
        return None
    principal_claims = principal.get("claims", [])
    user_id = request_headers.get("x-ms-client-principal-id") or _claim_value(
        principal_claims, "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/nameidentifier"
    )
    if not user_id:
        return None
    # github has no name claim, the login sits in urn:github:login instead
    # (google was the plan, kept as a fallback order in case it comes back)
    display_name = (
        _claim_value(
            principal_claims,
            "urn:github:login",
            "name",
            "given_name",
            "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/name",
        )
        or request_headers.get("x-ms-client-principal-name", "")
        or "CityPulse user"
    )
    if "@" in display_name:
        display_name = display_name.split("@")[0]
    return SignedInUser(
        user_id=user_id,
        display_name=display_name[:60],
        identity_provider=principal.get("auth_typ") or request_headers.get("x-ms-client-principal-idp", "unknown"),
    )
