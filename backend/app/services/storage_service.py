"""Private challenge image storage.

Production uses a private Supabase Storage bucket through the service-role REST API.
For local development and automated tests, files are kept outside the frontend and
served only through short-lived HMAC-signed URLs.
"""
from __future__ import annotations

import hashlib
import hmac
import io
import secrets
import time
import uuid
from pathlib import Path
from urllib.parse import quote

import httpx
from PIL import Image

from app.core.config import get_settings

settings = get_settings()

ALLOWED_IMAGES: dict[str, tuple[str, str]] = {
    "image/jpeg": ("jpg", "JPEG"),
    "image/png": ("png", "PNG"),
    "image/webp": ("webp", "WEBP"),
}


class StorageError(RuntimeError):
    pass


def detect_image_type(data: bytes) -> str:
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    raise ValueError("Unsupported image format. Upload a JPEG, PNG or WebP file.")


def sanitise_image(data: bytes, mime: str) -> bytes:
    """Create a clean copy without EXIF or other metadata. Only used when explicitly requested."""
    fmt = ALLOWED_IMAGES[mime][1]
    with Image.open(io.BytesIO(data)) as image:
        image.load()
        clean = Image.new(image.mode, image.size)
        clean.putdata(list(image.getdata()))
        output = io.BytesIO()
        if fmt == "JPEG":
            if clean.mode not in ("RGB", "L", "CMYK"):
                clean = clean.convert("RGB")
            clean.save(output, format="JPEG", quality=95)
        elif fmt == "PNG":
            clean.save(output, format="PNG")
        else:
            clean.save(output, format="WEBP", quality=95)
        return output.getvalue()


class StorageService:
    def __init__(self) -> None:
        # Read settings at call time so tests can point local storage at a temporary folder.
        self._settings = get_settings()

    @property
    def backend(self) -> str:
        return "supabase" if self._settings.uses_supabase_storage else "local"

    @property
    def local_root(self) -> Path:
        root = Path(self._settings.local_storage_dir)
        if not root.is_absolute():
            root = Path.cwd() / root
        root.mkdir(parents=True, exist_ok=True)
        return root.resolve()

    # ------------------------------------------------------------------ validation
    def validate_incoming(self, data: bytes, filename: str | None) -> dict:
        if not data:
            raise ValueError("The uploaded image is empty.")
        if len(data) > self._settings.max_image_bytes:
            raise ValueError(f"Image is too large. Maximum size is {self._settings.max_image_bytes // (1024 * 1024)} MB.")
        mime = detect_image_type(data)
        safe_name = Path(filename or "challenge").name.replace("\x00", "").strip() or "challenge"
        if len(safe_name) > 240:
            stem, dot, ext = safe_name.rpartition(".")
            safe_name = (stem[:230] + (dot + ext[:10] if dot else ""))
        if "." not in safe_name:
            safe_name = f"{safe_name}.{ALLOWED_IMAGES[mime][0]}"
        return {"mime": mime, "filename": safe_name, "size": len(data)}

    # ------------------------------------------------------------------ Supabase
    def _supabase_headers(self, content_type: str | None = None) -> dict[str, str]:
        key = self._settings.supabase_service_role_key
        if not self._settings.supabase_url or not key:
            raise StorageError("Supabase Storage is not configured. Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY.")
        headers = {"apikey": key, "Authorization": f"Bearer {key}"}
        if content_type:
            headers["Content-Type"] = content_type
        return headers

    def _object_url(self, path: str) -> str:
        bucket = quote(self._settings.supabase_storage_bucket, safe="")
        return f"{self._settings.supabase_url}/storage/v1/object/{bucket}/{quote(path, safe='/')}"

    def ensure_bucket(self) -> dict:
        if not self._settings.uses_supabase_storage:
            return {"backend": "local", "message": "Local storage does not need a bucket."}
        bucket = self._settings.supabase_storage_bucket
        url = f"{self._settings.supabase_url}/storage/v1/bucket/{quote(bucket, safe='')}"
        with httpx.Client(timeout=30) as client:
            existing = client.get(url, headers=self._supabase_headers())
            if existing.status_code == 200:
                return {"backend": "supabase", "bucket": bucket, "created": False}
            payload = {
                "id": bucket,
                "name": bucket,
                "public": False,
                "file_size_limit": self._settings.max_image_bytes,
                "allowed_mime_types": list(ALLOWED_IMAGES.keys()),
            }
            created = client.post(
                f"{self._settings.supabase_url}/storage/v1/bucket",
                headers=self._supabase_headers("application/json"),
                json=payload,
            )
            if created.status_code not in (200, 201):
                raise StorageError(f"Could not create Supabase bucket '{bucket}' (HTTP {created.status_code}): {created.text[:300]}")
        return {"backend": "supabase", "bucket": bucket, "created": True}

    # ------------------------------------------------------------------ upload / delete
    def upload_image(self, challenge_id: uuid.UUID, data: bytes, filename: str | None, sanitise: bool = False) -> dict:
        info = self.validate_incoming(data, filename)
        stored = data
        sanitised = False
        if sanitise:
            try:
                stored = sanitise_image(data, info["mime"])
            except Exception as exc:  # Pillow raises several exception types
                raise ValueError(f"Could not create a sanitised image copy: {exc}") from exc
            sanitised = True
        ext = ALLOWED_IMAGES[info["mime"]][0]
        path = f"challenges/{challenge_id}/{uuid.uuid4().hex}.{ext}"
        if self.backend == "supabase":
            try:
                response = httpx.post(
                    self._object_url(path),
                    headers={**self._supabase_headers(info["mime"]), "x-upsert": "false", "cache-control": "3600"},
                    content=stored,
                    timeout=60,
                )
            except httpx.HTTPError as exc:
                raise StorageError("Could not reach Supabase Storage. Check the Supabase URL and network access.") from exc
            if response.status_code not in (200, 201):
                raise StorageError(f"Supabase Storage upload failed (HTTP {response.status_code}): {response.text[:300]}")
        else:
            target = (self.local_root / path).resolve()
            if self.local_root not in target.parents:
                raise StorageError("Invalid storage path.")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(stored)
        return {
            "path": path,
            "filename": info["filename"],
            "mime": info["mime"],
            "size": len(stored),
            "sanitized": sanitised,
        }

    def delete_image(self, path: str | None) -> None:
        if not path:
            return
        if self.backend == "supabase":
            try:
                httpx.delete(self._object_url(path), headers=self._supabase_headers(), timeout=30)
            except httpx.HTTPError:
                pass
            return
        target = (self.local_root / path).resolve()
        if self.local_root in target.parents and target.is_file():
            target.unlink(missing_ok=True)

    # ------------------------------------------------------------------ authorised URLs
    def _local_signature(self, challenge_id: uuid.UUID, expires: int) -> str:
        message = f"local-media:{challenge_id}:{expires}".encode()
        return hmac.new(self._settings.media_signing_secret.encode(), message, hashlib.sha256).hexdigest()

    def verify_local_signature(self, challenge_id: uuid.UUID, expires: int, signature: str) -> bool:
        if expires < int(time.time()):
            return False
        expected = self._local_signature(challenge_id, expires)
        return hmac.compare_digest(expected, signature or "")

    def create_signed_image_url(self, challenge_id: uuid.UUID, image_path: str | None) -> str | None:
        if not image_path:
            return None
        ttl = self._settings.signed_url_ttl_seconds
        if self.backend == "supabase":
            bucket = quote(self._settings.supabase_storage_bucket, safe="")
            url = f"{self._settings.supabase_url}/storage/v1/object/sign/{bucket}/{quote(image_path, safe='/')}"
            try:
                response = httpx.post(url, headers=self._supabase_headers("application/json"), json={"expiresIn": ttl}, timeout=30)
            except httpx.HTTPError as exc:
                raise StorageError("Could not reach Supabase Storage to sign the image URL.") from exc
            if response.status_code not in (200, 201):
                raise StorageError(f"Could not create a signed image URL (HTTP {response.status_code}).")
            signed = response.json().get("signedURL") or response.json().get("signedUrl")
            if not signed:
                raise StorageError("Supabase did not return a signed URL.")
            if signed.startswith("http"):
                return signed
            if signed.startswith("/storage/v1/"):
                return f"{self._settings.supabase_url}{signed}"
            return f"{self._settings.supabase_url}/storage/v1/{signed.lstrip('/')}"
        expires = int(time.time()) + ttl
        signature = self._local_signature(challenge_id, expires)
        return (
            f"{self._settings.public_base_url}{self._settings.api_v1_prefix}"
            f"/challenges/{challenge_id}/image?exp={expires}&sig={signature}"
        )

    def read_local_image(self, image_path: str) -> bytes:
        target = (self.local_root / image_path).resolve()
        if self.local_root not in target.parents or not target.is_file():
            raise FileNotFoundError("Image not found.")
        return target.read_bytes()


storage_service = StorageService()
