from __future__ import annotations
import base64, hashlib, json, os, tempfile, uuid
from pathlib import Path
from typing import Any

MAX_BYTES = 32 * 1024 * 1024
BIRDEYE_DIR = Path(__file__).resolve().parents[2]
CONFIG_PATH = BIRDEYE_DIR / "config" / "config.json"
CREATIVE_IMAGE_ROOT = BIRDEYE_DIR / "state" / "images"


def _enabled_roots(config_path: Path = CONFIG_PATH) -> list[tuple[Path, str]]:
    try:
        cfg = json.loads(config_path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return []
    out: list[tuple[Path, str]] = []
    for item in cfg.get("roots") or []:
        if not isinstance(item, dict) or not item.get("enabled", True):
            continue
        raw_path = item.get("path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            continue
        try:
            out.append((Path(raw_path).expanduser().resolve(), str(item.get("permission") or "read_only")))
        except OSError:
            continue
    return out


def validate_delivery_scope(
    params: dict[str, Any],
    config_path: Path = CONFIG_PATH,
) -> tuple[bool, str | None, str | None]:
    roots = _enabled_roots(config_path)
    requested = params.get("destination")
    if requested:
        try:
            dest = Path(str(requested)).expanduser().resolve()
        except OSError as exc:
            return False, f"Invalid destination path: {exc}", "image-delivery-destination-boundary"
        allowed_write = [CREATIVE_IMAGE_ROOT.resolve(), *(p for p, perm in roots if perm == "write_allowed")]
        if not any(dest.is_relative_to(root) for root in allowed_write):
            return (
                False,
                f"destination '{dest}' escapes CREATIVE_IMAGE_ROOT ({CREATIVE_IMAGE_ROOT}) and enabled write_allowed roots",
                "image-delivery-destination-boundary",
            )
    source_raw = params.get("source_path")
    if source_raw:
        try:
            src = Path(str(source_raw)).expanduser().resolve()
        except OSError as exc:
            return False, f"Invalid source_path: {exc}", "image-delivery-source-boundary"
        allowed_read = [(BIRDEYE_DIR / "state").resolve(), *(p for p, _ in roots)]
        if not any(src.is_relative_to(root) for root in allowed_read):
            return (
                False,
                f"source_path '{src}' escapes BirdEye state and enabled roots",
                "image-delivery-source-boundary",
            )
    return True, None, None


def deliver(params, *, config_path: Path = CONFIG_PATH):
    ok, reason, _ = validate_delivery_scope(params, config_path=config_path)
    if not ok:
        raise ValueError(reason or "Image delivery path outside permitted scope")
    requested = params.get("destination")
    if requested:
        destination = Path(requested).expanduser().resolve()
    else:
        extension = params.get("format", "png").lower().lstrip(".")
        if extension not in ("png", "jpg", "jpeg", "webp"):
            raise ValueError("Unsupported image format")
        destination = CREATIVE_IMAGE_ROOT / ("image-" + uuid.uuid4().hex + "." + extension)
    suffix = destination.suffix.lower()
    if suffix not in (".png", ".jpg", ".jpeg", ".webp"):
        raise ValueError("Unsupported image extension")
    keys = [k for k in ("source_path", "base64_data") if params.get(k)]
    if len(keys) != 1:
        raise ValueError("Supply exactly one source_path or base64_data")
    if keys[0] == "source_path":
        source = Path(params["source_path"]).expanduser().resolve()
        if source.stat().st_size > MAX_BYTES:
            raise ValueError("Source exceeds 32 MB")
        payload = source.read_bytes()
    else:
        payload = base64.b64decode(params["base64_data"], validate=True)
    if not payload or len(payload) > MAX_BYTES:
        raise ValueError("Invalid image size")
    if suffix == ".png" and not payload.startswith(bytes.fromhex("89504e470d0a1a0a")):
        raise ValueError("Invalid PNG signature")
    if suffix in (".jpg", ".jpeg") and not payload.startswith(bytes.fromhex("ffd8ff")):
        raise ValueError("Invalid JPEG signature")
    if suffix == ".webp" and not (payload.startswith(b"RIFF") and payload[8:12] == b"WEBP"):
        raise ValueError("Invalid WebP signature")
    digest = hashlib.sha256(payload).hexdigest()
    if params.get("sha256") and digest.lower() != params["sha256"].lower():
        raise ValueError("SHA-256 mismatch")
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".image-delivery-", dir=str(destination.parent))
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(payload)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, destination)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    actual = hashlib.sha256(destination.read_bytes()).hexdigest()
    if actual != digest:
        raise IOError("Verification failed")
    return {"ok": True, "path": str(destination), "bytes": len(payload), "sha256": actual}
