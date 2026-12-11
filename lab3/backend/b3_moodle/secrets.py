import os
from pathlib import Path
from uuid import UUID, uuid4

DEMO_TOKEN = "studytask-local-read-only"


def secret_directory() -> Path:
    default = Path(__file__).resolve().parents[1] / ".secrets"
    return Path(os.environ.get("STUDYTASK_SECRET_DIR", str(default)))


def read_token(reference: str) -> str:
    if reference == "local-demo":
        return DEMO_TOKEN if os.environ.get("STUDYTASK_DEMO") == "1" else ""
    if reference.startswith("file:"):
        try:
            filename = UUID(reference.removeprefix("file:")).hex
            return (secret_directory() / filename).read_text(encoding="utf-8")
        except (ValueError, OSError):
            return ""
    return os.environ.get(reference, "")


def store_token(token: str) -> tuple[str, Path]:
    directory = secret_directory()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    identifier = uuid4()
    path = directory / identifier.hex
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            file.write(token)
    except OSError:
        path.unlink(missing_ok=True)
        raise
    return f"file:{identifier}", path
