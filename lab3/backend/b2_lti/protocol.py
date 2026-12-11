import secrets
from dataclasses import dataclass
from hashlib import sha256
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
import jwt

LTI = "https://purl.imsglobal.org/spec/lti/claim/"
MEMBERSHIP = "http://purl.imsglobal.org/vocab/lis/v2/membership#"
ADMIN_ROLES = {
    MEMBERSHIP + "Administrator",
    "http://purl.imsglobal.org/vocab/lis/v2/institution/person#Administrator",
    "http://purl.imsglobal.org/vocab/lis/v2/system/person#Administrator",
}
STATE_TTL_SECONDS = 300


class InvalidLaunch(Exception):
    pass


class PlatformUnavailable(Exception):
    pass


@dataclass(frozen=True)
class Registration:
    issuer: str
    client_id: str
    deployment_id: str
    auth_url: str
    jwks_url: str


@dataclass(frozen=True)
class LaunchIdentity:
    subject: str
    moodle_user_id: int | None
    context_id: str
    moodle_course_id: int | None
    name: str
    email: str | None
    role: str
    moodle_assignment_id: int | None = None


def secret() -> str:
    return secrets.token_urlsafe(32)


def digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


def launch_redirect(
    registration: Registration, redirect_uri: str, state: str, nonce: str,
    login_hint: str, message_hint: str | None,
) -> str:
    endpoint = urlsplit(registration.auth_url)
    params = dict(parse_qsl(endpoint.query))
    params.update(
        scope="openid", response_type="id_token", response_mode="form_post", prompt="none",
        client_id=registration.client_id, redirect_uri=redirect_uri, state=state,
        nonce=nonce, login_hint=login_hint,
    )
    if message_hint:
        params["lti_message_hint"] = message_hint
    return urlunsplit(endpoint._replace(query=urlencode(params)))


def _moodle_id(value) -> int | None:
    if isinstance(value, (int, str)) and not isinstance(value, bool):
        try:
            parsed = int(value)
        except ValueError:
            return None
        if 0 < parsed < 2**63:
            return parsed
    return None


def _parse_identity(claims: dict) -> LaunchIdentity:
    context = claims.get(LTI + "context")
    custom = claims.get(LTI + "custom", {})
    roles = claims.get(LTI + "roles")
    subject = claims["sub"]
    if (
        not isinstance(context, dict) or not isinstance(context.get("id"), str)
        or not 0 < len(context["id"]) <= 255
        or not isinstance(custom, dict) or not isinstance(roles, list)
        or any(not isinstance(role, str) for role in roles)
        or not 0 < len(subject) <= 255
    ):
        raise InvalidLaunch
    if MEMBERSHIP + "Instructor" in roles:
        role = "teacher"
    elif MEMBERSHIP + "Learner" in roles:
        role = "student"
    elif ADMIN_ROLES.intersection(roles):
        role = "admin"
    else:
        raise InvalidLaunch
    assignment_id = _moodle_id(custom.get("studytask_assignment_id"))
    if "studytask_assignment_id" in custom and assignment_id is None:
        raise InvalidLaunch
    name = claims.get("name")
    email = claims.get("email")
    return LaunchIdentity(
        subject=subject,
        moodle_user_id=_moodle_id(custom.get("studytask_user_id", subject)),
        context_id=context["id"],
        moodle_course_id=_moodle_id(custom.get("studytask_course_id", context["id"])),
        name=name.strip()[:255] if isinstance(name, str) and name.strip() else f"Пользователь Moodle {subject}"[:255],
        email=email[:254] if isinstance(email, str) else None,
        role=role,
        moodle_assignment_id=assignment_id,
    )


async def validate_launch(
    token: str, registration: Registration, nonce_digest: str, redirect_uri: str, *, transport=None
) -> LaunchIdentity:
    if not token or len(token) > 20000:
        raise InvalidLaunch
    try:
        header = jwt.get_unverified_header(token)
        if header.get("alg") != "RS256" or not isinstance(header.get("kid"), str):
            raise InvalidLaunch
    except jwt.PyJWTError:
        raise InvalidLaunch from None

    try:
        async with httpx.AsyncClient(timeout=5, transport=transport) as client:
            response = await client.get(registration.jwks_url)
            response.raise_for_status()
            keys = response.json()["keys"]
        candidates = [
            key for key in keys
            if key.get("kid") == header["kid"] and key.get("kty") == "RSA"
            and key.get("use", "sig") == "sig" and key.get("alg", "RS256") == "RS256"
        ]
    except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
        raise PlatformUnavailable from None
    if len(candidates) != 1:
        raise InvalidLaunch

    try:
        claims = jwt.decode(
            token, jwt.PyJWK.from_dict(candidates[0]).key, algorithms=["RS256"],
            audience=registration.client_id, issuer=registration.issuer, leeway=15,
            options={"require": ["iss", "sub", "aud", "iat", "exp", "nonce"]},
        )
    except (jwt.PyJWTError, TypeError, ValueError):
        raise InvalidLaunch from None
    nonce = claims["nonce"]
    audience = claims["aud"]
    authorized_party = claims.get("azp")
    if (
        not isinstance(nonce, str)
        or not secrets.compare_digest(digest(nonce), nonce_digest)
        or (isinstance(audience, list) and len(audience) > 1 and authorized_party != registration.client_id)
        or (authorized_party is not None and authorized_party != registration.client_id)
        or claims.get(LTI + "message_type") != "LtiResourceLinkRequest"
        or claims.get(LTI + "version") != "1.3.0"
        or claims.get(LTI + "deployment_id") != registration.deployment_id
        or claims.get(LTI + "target_link_uri") != redirect_uri
    ):
        raise InvalidLaunch
    resource_link = claims.get(LTI + "resource_link")
    if not isinstance(resource_link, dict) or not resource_link.get("id"):
        raise InvalidLaunch
    return _parse_identity(claims)
