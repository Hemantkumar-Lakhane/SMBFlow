"""Secure tenant-isolated local filesystem storage for AER Phase 6 artifacts."""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import stat
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional

from core.reporting.exceptions import (
    ReportNotFoundError,
    ReportStorageError,
    ReportStorageSecurityError,
    TenantAccessError,
)
from core.reporting.rendering.base import (
    FORMAT_CONTENT_TYPES,
    SUPPORTED_RENDER_FORMATS,
    IntegrityVerificationResult,
    StoredArtifactMeta,
)

DEFAULT_AER_STORAGE_DIR = "./data/reports"
_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_FORBIDDEN_PUBLIC_DIR_NAMES = frozenset({"frontend", "uploads", "static", "public"})
_STRICT_FORMAT_RE = re.compile(r"^[a-z0-9]+$")
_STRICT_VERSION_RE = re.compile(r"^[a-z0-9]{6,32}$")
_STRICT_FILENAME_RE = re.compile(r"^report(?:\.([a-z0-9]{6,32}))?\.(pdf|html|txt|docx)$")
_FORBIDDEN_REF_CHARS = ("\\", "..", "\x00", ":")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_uuid(value: object, field_name: str) -> str:
    """Validate and canonicalize a UUID string so paths only use safe hex-hyphen IDs."""
    raw = str(value or "").strip()
    if not raw:
        raise TenantAccessError(f"{field_name} is required and cannot be empty.")
    try:
        return str(uuid.UUID(raw))
    except (ValueError, TypeError, AttributeError) as exc:
        if field_name == "organization_id":
            raise TenantAccessError(f"Invalid organization_id format: {raw!r}") from exc
        raise ReportStorageSecurityError(f"Invalid {field_name} format: {raw!r}") from exc


def _normalize_format(fmt: object) -> str:
    normalized = str(fmt or "").strip().lower()
    if not _STRICT_FORMAT_RE.match(normalized) or normalized not in SUPPORTED_RENDER_FORMATS:
        raise ReportStorageSecurityError(f"Unsupported report artifact format: {fmt!r}")
    return normalized


def _normalize_version_id(version_id: Optional[object]) -> Optional[str]:
    if version_id is None:
        return None
    cleaned = str(version_id).strip().lower()
    if not cleaned:
        return None
    if not _STRICT_VERSION_RE.match(cleaned):
        raise ReportStorageSecurityError("Invalid report artifact version_id format.")
    return cleaned


def _apply_posix_mode(path: Path, mode: int) -> None:
    """Apply restrictive POSIX permissions (0700 dirs / 0600 files); no-op on Windows."""
    if os.name == "nt":
        return
    try:
        os.chmod(path, mode)
    except OSError as exc:
        raise ReportStorageSecurityError("Failed to apply restrictive storage permissions.") from exc


def _validate_non_public_root(resolved_root: Path) -> None:
    """Reject storage roots located inside public, frontend, static, or upload directories."""
    forbidden_project_dirs = (
        (_PROJECT_ROOT / "frontend").resolve(),
        (_PROJECT_ROOT / "uploads").resolve(),
        (_PROJECT_ROOT / "static").resolve(),
        (_PROJECT_ROOT / "public").resolve(),
    )
    for forbidden in forbidden_project_dirs:
        if resolved_root == forbidden or resolved_root.is_relative_to(forbidden):
            raise ReportStorageSecurityError(
                "AER storage root must not be placed inside public, frontend, static, or upload directories."
            )
    if any(part.lower() in _FORBIDDEN_PUBLIC_DIR_NAMES for part in resolved_root.parts):
        raise ReportStorageSecurityError(
            "AER storage root path must not traverse frontend, static, public, or uploads folders."
        )


def _read_file_no_follow(target_path: Path) -> bytes:
    """Read a regular file safely, using O_NOFOLLOW on POSIX when available to narrow TOCTOU."""
    if target_path.is_symlink():
        raise ReportStorageSecurityError("Symlinked report artifact is forbidden.")
    o_nofollow = getattr(os, "O_NOFOLLOW", 0)
    if o_nofollow:
        flags = os.O_RDONLY | o_nofollow
        try:
            fd = os.open(str(target_path), flags)
        except FileNotFoundError as exc:
            raise ReportNotFoundError("Stored report artifact was not found.") from exc
        except OSError as exc:
            raise ReportStorageSecurityError(
                "Refusing to open report artifact safely (possible symlink or permission violation)."
            ) from exc
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise ReportStorageSecurityError("Stored report artifact is not a regular file.")
            with os.fdopen(fd, "rb") as fh:
                fd = -1
                return fh.read()
        finally:
            if fd != -1:
                try:
                    os.close(fd)
                except OSError:
                    pass
    return target_path.read_bytes()


class LocalReportStorage:
    """Tenant-scoped local filesystem storage with atomic writes, POSIX modes, and SHA-256 checks.

    Relative storage roots resolve deterministically relative to the SMBFlow repository root
    rather than `os.getcwd()`, and paths inside public/frontend/uploads directories are rejected.
    Artifacts use relative `storage_ref` strings:
      - Unversioned: ``{organization_id}/{instance_id}/{report_id}/report.{ext}``
      - Versioned:   ``{organization_id}/{instance_id}/{report_id}/report.{version_id}.{ext}``
    """

    def __init__(self, root_dir: Optional[str | Path] = None) -> None:
        configured = root_dir if root_dir is not None else os.getenv("AER_STORAGE_DIR", DEFAULT_AER_STORAGE_DIR)
        raw_root = str(configured or "").strip() or DEFAULT_AER_STORAGE_DIR
        candidate = Path(raw_root)
        if not candidate.is_absolute():
            candidate = _PROJECT_ROOT / candidate
        resolved = candidate.resolve()
        _validate_non_public_root(resolved)
        self._root_dir = resolved

    @property
    def root_dir(self) -> Path:
        """Resolved deterministic root directory for all stored report artifacts."""
        return self._root_dir

    def ensure_root(self) -> Path:
        """Create the root directory if needed with owner-only POSIX mode (0700) and verify confinement."""
        self._root_dir.mkdir(parents=True, exist_ok=True)
        if self._root_dir.is_symlink():
            raise ReportStorageSecurityError("Storage root directory must not be a symlink.")
        resolved = self._root_dir.resolve()
        if resolved != self._root_dir:
            raise ReportStorageSecurityError("Storage root directory resolution mismatch.")
        _validate_non_public_root(resolved)
        _apply_posix_mode(self._root_dir, 0o700)
        return self._root_dir

    @staticmethod
    def build_storage_ref(
        organization_id: object,
        instance_id: object,
        report_id: object,
        fmt: object,
        *,
        version_id: Optional[object] = None,
    ) -> str:
        """Construct a validated relative storage reference containing no OS-specific paths."""
        org_uuid = _normalize_uuid(organization_id, "organization_id")
        inst_uuid = _normalize_uuid(instance_id, "instance_id")
        rep_uuid = _normalize_uuid(report_id, "report_id")
        ext = _normalize_format(fmt)
        ver = _normalize_version_id(version_id)
        if ver:
            return f"{org_uuid}/{inst_uuid}/{rep_uuid}/report.{ver}.{ext}"
        return f"{org_uuid}/{inst_uuid}/{rep_uuid}/report.{ext}"

    def parse_storage_ref(self, storage_ref: object) -> tuple[str, str, str, str]:
        """Validate and split a relative storage reference into canonical components."""
        raw = str(storage_ref or "").strip()
        if not raw:
            raise ReportStorageSecurityError("Storage reference cannot be empty.")
        if raw.startswith("/") or any(token in raw for token in _FORBIDDEN_REF_CHARS):
            raise ReportStorageSecurityError("Storage reference contains forbidden path characters.")
        parts = raw.split("/")
        if len(parts) != 4:
            raise ReportStorageSecurityError(
                "Storage reference must follow {org_id}/{instance_id}/{report_id}/report[.<ver>].{ext}."
            )
        org_part, inst_part, rep_part, filename = parts
        match = _STRICT_FILENAME_RE.match(filename)
        if not match:
            raise ReportStorageSecurityError("Storage reference filename is invalid.")
        ver_part = match.group(1)
        ext_part = match.group(2)
        org_uuid = _normalize_uuid(org_part, "organization_id")
        inst_uuid = _normalize_uuid(inst_part, "instance_id")
        rep_uuid = _normalize_uuid(rep_part, "report_id")
        ext = _normalize_format(ext_part)
        canonical = (
            f"{org_uuid}/{inst_uuid}/{rep_uuid}/report.{ver_part}.{ext}"
            if ver_part
            else f"{org_uuid}/{inst_uuid}/{rep_uuid}/report.{ext}"
        )
        if canonical != raw:
            raise ReportStorageSecurityError("Storage reference components are not in canonical format.")
        return org_uuid, inst_uuid, rep_uuid, ext

    def _resolve_confined_path(
        self,
        *,
        organization_id: object,
        storage_ref: object,
        expected_instance_id: Optional[object] = None,
        expected_report_id: Optional[object] = None,
        for_write: bool = False,
    ) -> tuple[Path, str, str, str, str]:
        """Enforce tenant ownership and strict directory/symlink confinement inside root_dir."""
        caller_org = _normalize_uuid(organization_id, "organization_id")
        ref_org, ref_inst, ref_rep, ref_ext = self.parse_storage_ref(storage_ref)
        filename = str(storage_ref).split("/")[-1]

        if ref_org != caller_org:
            raise TenantAccessError("Cross-tenant report artifact access is forbidden.")
        if expected_instance_id is not None:
            exp_inst = _normalize_uuid(expected_instance_id, "instance_id")
            if ref_inst != exp_inst:
                raise TenantAccessError("Storage reference does not belong to the requested workflow instance.")
        if expected_report_id is not None:
            exp_rep = _normalize_uuid(expected_report_id, "report_id")
            if ref_rep != exp_rep:
                raise TenantAccessError("Storage reference does not belong to the requested execution report.")

        root = self.ensure_root() if for_write else self._root_dir
        if root.is_symlink():
            raise ReportStorageSecurityError("Storage root symlink is forbidden.")

        org_dir = root / ref_org
        inst_dir = org_dir / ref_inst
        rep_dir = inst_dir / ref_rep

        if for_write:
            for d in (org_dir, inst_dir, rep_dir):
                if d.exists() and d.is_symlink():
                    raise ReportStorageSecurityError("Symlinked directory inside report storage is forbidden.")
                d.mkdir(exist_ok=True)
                if d.is_symlink():
                    raise ReportStorageSecurityError("Symlinked directory inside report storage is forbidden.")
                resolved_d = d.resolve()
                if not resolved_d.is_relative_to(root):
                    raise ReportStorageSecurityError("Storage directory resolved outside storage root.")
                _apply_posix_mode(d, 0o700)

            target_path = rep_dir / filename
            if target_path.exists() and target_path.is_symlink():
                raise ReportStorageSecurityError("Symlinked report artifact is forbidden.")
            resolved_target = target_path.resolve()
            if not resolved_target.is_relative_to(root):
                raise ReportStorageSecurityError("Target artifact resolved outside storage root.")
            return resolved_target, ref_org, ref_inst, ref_rep, ref_ext

        candidate = rep_dir / filename
        for check_path in (org_dir, inst_dir, rep_dir, candidate):
            if check_path.is_symlink():
                raise ReportStorageSecurityError("Symlinked path inside report storage is forbidden.")
        resolved_candidate = candidate.resolve()
        if not resolved_candidate.is_relative_to(root):
            raise ReportStorageSecurityError("Resolved artifact path escapes storage root.")
        return resolved_candidate, ref_org, ref_inst, ref_rep, ref_ext

    def save_artifact(
        self,
        *,
        organization_id: object,
        instance_id: object,
        report_id: object,
        fmt: object,
        content: bytes,
        expected_sha256: Optional[str] = None,
        version_id: Optional[object] = None,
    ) -> StoredArtifactMeta:
        """Atomically persist artifact bytes with owner-only permissions and SHA-256 checksum."""
        if not isinstance(content, (bytes, bytearray)) or len(content) == 0:
            raise ReportStorageError("Cannot store empty report artifact content.")
        payload = bytes(content)

        digest = hashlib.sha256(payload).hexdigest()
        if expected_sha256 is not None and not hmac.compare_digest(digest, str(expected_sha256).lower()):
            raise ReportStorageError("Rendered artifact checksum mismatch before storage write.")

        ver = _normalize_version_id(version_id)
        storage_ref = self.build_storage_ref(
            organization_id,
            instance_id,
            report_id,
            fmt,
            version_id=ver,
        )
        target_path, _, _, _, ext = self._resolve_confined_path(
            organization_id=organization_id,
            storage_ref=storage_ref,
            expected_instance_id=instance_id,
            expected_report_id=report_id,
            for_write=True,
        )

        tmp_prefix = f".tmp_aer_{ver}_" if ver else ".tmp_aer_"
        tmp_path: Optional[Path] = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=str(target_path.parent),
                prefix=tmp_prefix,
                suffix=f".{ext}",
                delete=False,
            ) as tmp_file:
                tmp_path = Path(tmp_file.name)
                _apply_posix_mode(tmp_path, 0o600)
                tmp_file.write(payload)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())
            if target_path.parent.is_symlink() or (target_path.exists() and target_path.is_symlink()):
                raise ReportStorageSecurityError("Symlinked destination encountered during atomic replace.")
            os.replace(str(tmp_path), str(target_path))
            tmp_path = None
            _apply_posix_mode(target_path, 0o600)
        except ReportStorageSecurityError:
            raise
        except OSError as exc:
            raise ReportStorageError(f"Failed to store {ext.upper()} report artifact safely.") from exc
        finally:
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass

        return StoredArtifactMeta(
            format=ext,
            storage_ref=storage_ref,
            filename=f"report.{ext}",
            content_type=FORMAT_CONTENT_TYPES[ext],
            size_bytes=len(payload),
            sha256=digest,
            created_at=_utcnow(),
            status="completed",
        )

    def delete_artifact_ref(
        self,
        *,
        organization_id: object,
        storage_ref: object,
        expected_instance_id: Optional[object] = None,
        expected_report_id: Optional[object] = None,
    ) -> bool:
        """Delete a confined artifact file safely (e.g. un-committed attempt cleanup)."""
        target_path, _, _, _, _ = self._resolve_confined_path(
            organization_id=organization_id,
            storage_ref=storage_ref,
            expected_instance_id=expected_instance_id,
            expected_report_id=expected_report_id,
            for_write=False,
        )
        if not target_path.exists():
            return False
        if target_path.is_symlink() or not target_path.is_file():
            raise ReportStorageSecurityError("Refusing to delete non-regular or symlinked file.")
        try:
            target_path.unlink(missing_ok=True)
            return True
        except OSError:
            return False

    def cleanup_report_directory(
        self,
        *,
        organization_id: object,
        instance_id: object,
        report_id: object,
        keep_storage_refs: Iterable[str] = (),
        include_temp: bool = True,
    ) -> int:
        """Remove unreferenced stale artifact/temp files in one report dir while preserving committed files."""
        org_uuid = _normalize_uuid(organization_id, "organization_id")
        inst_uuid = _normalize_uuid(instance_id, "instance_id")
        rep_uuid = _normalize_uuid(report_id, "report_id")

        keep_names: set[str] = set()
        for ref in keep_storage_refs:
            try:
                r_org, r_inst, r_rep, _ = self.parse_storage_ref(ref)
                if r_org == org_uuid and r_inst == inst_uuid and r_rep == rep_uuid:
                    keep_names.add(str(ref).split("/")[-1])
            except Exception:
                continue

        rep_dir = self._root_dir / org_uuid / inst_uuid / rep_uuid
        if not rep_dir.exists() or rep_dir.is_symlink():
            return 0
        resolved_rep = rep_dir.resolve()
        if not resolved_rep.is_relative_to(self._root_dir):
            return 0

        removed = 0
        for child in resolved_rep.iterdir():
            if child.is_symlink() or not child.is_file():
                continue
            name = child.name
            if name.startswith(".tmp_aer_"):
                if include_temp:
                    try:
                        child.unlink(missing_ok=True)
                        removed += 1
                    except OSError:
                        pass
            elif name.startswith("report.") and name not in keep_names:
                try:
                    child.unlink(missing_ok=True)
                    removed += 1
                except OSError:
                    pass
        return removed

    def read_artifact_bytes(
        self,
        *,
        organization_id: object,
        storage_ref: object,
        expected_instance_id: Optional[object] = None,
        expected_report_id: Optional[object] = None,
    ) -> bytes:
        """Read stored artifact bytes after verifying tenant ownership and path confinement."""
        target_path, _, _, _, ext = self._resolve_confined_path(
            organization_id=organization_id,
            storage_ref=storage_ref,
            expected_instance_id=expected_instance_id,
            expected_report_id=expected_report_id,
            for_write=False,
        )
        if not target_path.exists() or not target_path.is_file():
            raise ReportNotFoundError(f"Stored {ext.upper()} report artifact was not found.")
        try:
            return _read_file_no_follow(target_path)
        except ReportNotFoundError:
            raise
        except ReportStorageSecurityError:
            raise
        except OSError as exc:
            raise ReportStorageError(f"Failed to read {ext.upper()} report artifact.") from exc

    def verify_artifact_integrity(
        self,
        *,
        organization_id: object,
        storage_ref: object,
        expected_sha256: Optional[str],
        fmt: Optional[object] = None,
        instance_id: Optional[object] = None,
        report_id: Optional[object] = None,
    ) -> IntegrityVerificationResult:
        """Verify stored artifact bytes against the recorded SHA-256 digest.

        SHA-256 verification establishes file integrity against the persisted checksum
        snapshot; it does not independently prove tamper-proof external provenance.
        """
        ref_org, ref_inst, ref_rep, ref_ext = self.parse_storage_ref(storage_ref)
        caller_org = _normalize_uuid(organization_id, "organization_id")
        if ref_org != caller_org:
            raise TenantAccessError("Cross-tenant artifact integrity verification is forbidden.")
        if instance_id is not None and ref_inst != _normalize_uuid(instance_id, "instance_id"):
            raise TenantAccessError("Artifact instance_id does not match requested instance.")
        if report_id is not None and ref_rep != _normalize_uuid(report_id, "report_id"):
            raise TenantAccessError("Artifact report_id does not match requested report.")

        effective_fmt = _normalize_format(fmt) if fmt is not None else ref_ext
        if effective_fmt != ref_ext:
            raise ReportStorageSecurityError("Artifact format mismatch against storage reference.")

        expected_clean = str(expected_sha256 or "").strip().lower()
        if not expected_clean or len(expected_clean) != 64 or not re.match(r"^[0-9a-f]{64}$", expected_clean):
            return IntegrityVerificationResult(
                verified=False,
                status="invalid",
                format=effective_fmt,
                organization_id=caller_org,
                instance_id=ref_inst,
                report_id=ref_rep,
                storage_ref=str(storage_ref),
                expected_sha256=expected_clean or None,
                actual_sha256=None,
                size_bytes=None,
                message="Recorded SHA-256 checksum is missing or invalid.",
            )

        target_path, _, _, _, _ = self._resolve_confined_path(
            organization_id=caller_org,
            storage_ref=storage_ref,
            expected_instance_id=ref_inst,
            expected_report_id=ref_rep,
            for_write=False,
        )
        if not target_path.exists() or not target_path.is_file():
            return IntegrityVerificationResult(
                verified=False,
                status="missing",
                format=effective_fmt,
                organization_id=caller_org,
                instance_id=ref_inst,
                report_id=ref_rep,
                storage_ref=str(storage_ref),
                expected_sha256=expected_clean,
                actual_sha256=None,
                size_bytes=None,
                message="Report artifact file is missing from storage.",
            )

        try:
            payload = _read_file_no_follow(target_path)
        except ReportNotFoundError:
            return IntegrityVerificationResult(
                verified=False,
                status="missing",
                format=effective_fmt,
                organization_id=caller_org,
                instance_id=ref_inst,
                report_id=ref_rep,
                storage_ref=str(storage_ref),
                expected_sha256=expected_clean,
                actual_sha256=None,
                size_bytes=None,
                message="Report artifact file is missing from storage.",
            )
        except ReportStorageSecurityError:
            raise
        except OSError as exc:
            raise ReportStorageError("Failed to read report artifact during verification.") from exc

        actual_sha256 = hashlib.sha256(payload).hexdigest()
        matches = hmac.compare_digest(actual_sha256, expected_clean)
        return IntegrityVerificationResult(
            verified=matches,
            status="verified" if matches else "mismatch",
            format=effective_fmt,
            organization_id=caller_org,
            instance_id=ref_inst,
            report_id=ref_rep,
            storage_ref=str(storage_ref),
            expected_sha256=expected_clean,
            actual_sha256=actual_sha256,
            size_bytes=len(payload),
            message=(
                "Artifact SHA-256 checksum matches recorded metadata."
                if matches
                else "Artifact SHA-256 checksum does NOT match recorded metadata."
            ),
        )


ReportStorage = LocalReportStorage
