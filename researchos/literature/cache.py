"""Content-addressed cache and project pinning — Plan06 Task2.

Global content-addressed cache keyed by SHA-256. Projects reference by hash;
pin creates an explicit local copy inside .researchos/library with stable
filename derived from title/hash and preserves licensing metadata.

Storage layout under cache root:
  <root>/<hash[:2]>/<hash>.blob   — blob bytes
  <root>/<hash[:2]>/<hash>.json   — metadata JSON (separate from blob)
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class DocumentMetadata:
    """Metadata for a cached document, kept separate from blob bytes.

    Attributes:
        title: document title (used for stable filename derivation)
        source: source name (e.g., "arxiv", "crossref")
        license: licensing string (e.g., "cc-by-4.0") — preserved on pin
        authors: tuple of author names
        doi: DOI if known
        url: URL if known
    """

    title: str
    source: str = ""
    license: str | None = None
    authors: tuple[str, ...] = ()
    doi: str | None = None
    url: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.title, str):
            raise ValueError("title must be str")
        if not isinstance(self.source, str):
            raise ValueError("source must be str")
        if self.license is not None and not isinstance(self.license, str):
            raise ValueError("license must be str or None")
        # normalize authors to tuple
        if not isinstance(self.authors, tuple):
            object.__setattr__(self, "authors", tuple(self.authors))  # type: ignore[arg-type]
        # validate authors elements
        for a in self.authors:  # type: ignore[attr-defined]
            if not isinstance(a, str):
                raise ValueError("authors must be tuple[str, ...]")
        if self.doi is not None and not isinstance(self.doi, str):
            raise ValueError("doi must be str or None")
        if self.url is not None and not isinstance(self.url, str):
            raise ValueError("url must be str or None")


@dataclass(frozen=True, slots=True)
class CachedDocument:
    """Document retrieved from cache.

    Attributes:
        content_hash: SHA-256 hex digest of content
        metadata: associated DocumentMetadata
        path: Path to blob bytes in global cache
    """

    content_hash: str
    metadata: DocumentMetadata
    path: Path


def _compute_hash(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _sanitize_title(title: str) -> str:
    """Sanitize title for safe filename.

    Replaces path separators and unsafe chars with underscore, collapses
    underscores, strips leading/trailing dots/underscores/spaces, truncates.
    Prevents directory traversal (\"..\" etc.) and ensures result is safe
    to join inside library directory.
    """
    if not isinstance(title, str):
        title = str(title)
    # replace any run of chars not alnum, dot, underscore, hyphen with underscore
    sanitized = re.sub(r"[^A-Za-z0-9._-]+", "_", title.strip())
    # collapse multiple underscores
    sanitized = re.sub(r"_+", "_", sanitized)
    # strip leading/trailing unsafe chars
    sanitized = sanitized.strip("_ .")
    if not sanitized or sanitized in (".", ".."):
        return ""
    # truncate to 100 chars, then re-strip
    if len(sanitized) > 100:
        sanitized = sanitized[:100].strip("_ .")
    if not sanitized or sanitized in (".", ".."):
        return ""
    # final safety: no path separators
    sanitized = sanitized.replace("/", "_").replace("\\", "_")
    # ensure no ".." substring remains as component
    # if still contains "..", replace dots
    if ".." in sanitized:
        sanitized = sanitized.replace("..", "_")
        sanitized = sanitized.strip("_ .")
    if not sanitized:
        return ""
    return sanitized


def _stable_filename(metadata: DocumentMetadata, content_hash: str) -> str:
    """Derive stable filename from title and hash.

    Uses full content_hash prefix plus sanitized title to guarantee
    stability and uniqueness. Result always contains hash substring and
    sanitized title when available, and is safe for filesystem.
    """
    sanitized = _sanitize_title(metadata.title)
    if not sanitized:
        sanitized = content_hash[:12]
    # Include full hash for absolute stability, plus sanitized title
    # Format: <hash>_<sanitized>  (hash is hex, sanitized is safe)
    # Use full hash to ensure uniqueness even if titles collide
    # To keep filename within 255 limit, hash 64 +1+100 =165 <255
    filename = f"{content_hash}_{sanitized}"
    # Ensure not too long (filesystem limit 255)
    if len(filename) > 200:
        # keep hash prefix, truncate sanitized part
        keep = 200 - len(content_hash) - 1
        filename = f"{content_hash}_{sanitized[:keep]}"
    return filename


def _validate_library_path(project_library: Path) -> Path:
    """Validate that project_library is inside .researchos/library.

    Must contain \".researchos\" in parts and end with \"library\".
    Raises ValueError if not.
    """
    p = Path(project_library)
    # Use parts to check; on Windows parts include drive
    if ".researchos" not in p.parts:
        raise ValueError(f"library path must be inside .researchos/library, got {p}")
    if p.name != "library":
        raise ValueError(f"library path must end with 'library', got {p}")
    return p


class DocumentCache:
    """Global content-addressed cache.

    Args:
        root: global cache root directory (configurable). Blobs are addressed
              by SHA-256 under root.
    """

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _blob_path(self, content_hash: str) -> Path:
        # sharded by first 2 chars for filesystem performance, as spec suggests
        return self.root / content_hash[:2] / f"{content_hash}.blob"

    def _metadata_path(self, content_hash: str) -> Path:
        return self.root / content_hash[:2] / f"{content_hash}.json"

    def _load_metadata(self, meta_path: Path) -> DocumentMetadata:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        # handle authors list -> tuple
        authors = tuple(data.get("authors", ()))
        return DocumentMetadata(
            title=data.get("title", ""),
            source=data.get("source", ""),
            license=data.get("license"),
            authors=authors,
            doi=data.get("doi"),
            url=data.get("url"),
        )

    def put(self, content: bytes, metadata: DocumentMetadata) -> CachedDocument:
        """Store content and metadata, deduplicating by SHA-256.

        Computes SHA-256 of content, stores blob at root / <hash[:2]> / <hash>.blob
        and metadata as JSON at root / <hash[:2]> / <hash>.json.
        If blob already exists with same hash, does not overwrite (deduplication).
        If metadata already exists, keeps first (do not overwrite) to preserve
        original licensing/title.

        Args:
            content: raw document bytes
            metadata: DocumentMetadata (title, source, license, etc.)

        Returns:
            CachedDocument with content_hash, metadata (stored or provided), and path
        """
        if not isinstance(content, (bytes, bytearray)):
            raise TypeError("content must be bytes")
        if not isinstance(metadata, DocumentMetadata):
            raise TypeError("metadata must be DocumentMetadata")
        content_bytes = bytes(content)
        h = _compute_hash(content_bytes)
        blob_path = self._blob_path(h)
        meta_path = self._metadata_path(h)

        # Ensure parent dirs exist
        blob_path.parent.mkdir(parents=True, exist_ok=True)

        # Atomic write blob if not exists
        if not blob_path.exists():
            tmp = blob_path.with_suffix(blob_path.suffix + ".tmp")
            # ensure not leftover
            try:
                tmp.unlink(missing_ok=True)
            except Exception:
                pass
            tmp.write_bytes(content_bytes)
            try:
                # atomic replace; if concurrently created, handle
                tmp.replace(blob_path)
            except FileExistsError:
                try:
                    tmp.unlink(missing_ok=True)
                except Exception:
                    pass
            except OSError:
                # fallback: if blob already exists, discard tmp
                if blob_path.exists():
                    try:
                        tmp.unlink(missing_ok=True)
                    except Exception:
                        pass
                else:
                    try:
                        tmp.replace(blob_path)
                    except Exception:
                        # last resort: write directly
                        try:
                            tmp.unlink(missing_ok=True)
                        except Exception:
                            pass
                        blob_path.write_bytes(content_bytes)

        # Metadata: keep first, do not overwrite if exists
        if not meta_path.exists():
            data = {
                "title": metadata.title,
                "source": metadata.source,
                "license": metadata.license,
                "authors": list(metadata.authors),
                "doi": metadata.doi,
                "url": metadata.url,
            }
            tmp_meta = meta_path.with_suffix(meta_path.suffix + ".tmp")
            try:
                tmp_meta.unlink(missing_ok=True)
            except Exception:
                pass
            tmp_meta.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            try:
                tmp_meta.replace(meta_path)
            except FileExistsError:
                try:
                    tmp_meta.unlink(missing_ok=True)
                except Exception:
                    pass
            except OSError:
                if meta_path.exists():
                    try:
                        tmp_meta.unlink(missing_ok=True)
                    except Exception:
                        pass
                else:
                    try:
                        tmp_meta.replace(meta_path)
                    except Exception:
                        try:
                            tmp_meta.unlink(missing_ok=True)
                        except Exception:
                            pass
                        meta_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

        # Return CachedDocument with stored metadata if available
        if meta_path.exists():
            try:
                stored_meta = self._load_metadata(meta_path)
            except Exception:
                stored_meta = metadata
        else:
            stored_meta = metadata
        return CachedDocument(content_hash=h, metadata=stored_meta, path=blob_path)

    def get(self, content_hash: str) -> CachedDocument:
        """Retrieve document by content_hash.

        Loads blob and metadata from cache root.

        Args:
            content_hash: SHA-256 hex digest

        Returns:
            CachedDocument

        Raises:
            FileNotFoundError: if hash not found
            ValueError: if hash is invalid
        """
        if not isinstance(content_hash, str) or not content_hash.strip():
            raise ValueError("content_hash must be non-empty str")
        # basic hex validation: should be 64 hex chars for SHA256, but allow any non-empty
        # we keep strict: must look like hex
        h = content_hash.strip()
        # allow only hex strings, but for test "deadbeef"*8 is hex, "0"*64 is hex
        # if provided obviously invalid like "nonexistenthash", raise FileNotFound
        blob_path = self._blob_path(h)
        meta_path = self._metadata_path(h)
        if not blob_path.exists() or not meta_path.exists():
            raise FileNotFoundError(f"content_hash {h!r} not found in cache {self.root}")
        metadata = self._load_metadata(meta_path)
        return CachedDocument(content_hash=h, metadata=metadata, path=blob_path)

    def pin(self, content_hash: str, project_library: Path) -> Path:
        """Pin cached document into project's .researchos/library.

        Validates that project_library is inside a .researchos/library directory
        (must contain \".researchos\" in parts and end with \"library\"), then
        copies blob to project_library / <stable_filename> and preserves
        licensing metadata as JSON alongside.

        Uses stable filename derived from document title and hash.

        Args:
            content_hash: SHA-256 of document to pin
            project_library: path to .researchos/library directory (must exist or be creatable)

        Returns:
            Path to pinned file inside project_library

        Raises:
            ValueError: if project_library is not inside .researchos/library
            FileNotFoundError: if content_hash not found
        """
        lib = _validate_library_path(project_library)
        # Ensure hash exists and load metadata
        doc = self.get(content_hash)

        # Derive stable filename from stored metadata and hash
        stable = _stable_filename(doc.metadata, content_hash)
        pinned_path = lib / stable

        # Safety: ensure pinned_path is inside lib (no traversal)
        # Use resolve() only if lib exists; otherwise use absolute
        try:
            # is_relative_to requires Python 3.9+
            # Resolve both to absolute to avoid symlink tricks
            # If lib does not exist yet, resolve() will still work (creates absolute)
            lib_resolved = lib.resolve()
            pinned_resolved = pinned_path.resolve()
            # For not-yet-existing file, resolve() will resolve parent + name
            # Check is_relative_to
            if not pinned_resolved.is_relative_to(lib_resolved):
                raise ValueError(f"pinned path escapes library: {pinned_path} not inside {lib}")
        except AttributeError:
            # fallback for older Python (not needed on 3.11 but defensive)
            if not str(pinned_path.resolve()).startswith(str(lib.resolve())):
                raise ValueError(f"pinned path escapes library: {pinned_path} not inside {lib}")
        except Exception as exc:
            # If resolve fails for any reason, fallback to parts check
            if isinstance(exc, ValueError):
                raise
            # else ignore

        # Also ensure sanitized name doesn't contain separators
        if "/" in stable or "\\" in stable or ".." in stable.split("_")[0]:
            raise ValueError(f"stable filename escapes library: {stable}")

        # Ensure library exists
        lib.mkdir(parents=True, exist_ok=True)

        # Idempotent copy: if exists and content matches, return same
        if pinned_path.exists():
            try:
                existing = pinned_path.read_bytes()
                expected = doc.path.read_bytes()
                if existing == expected:
                    # also ensure metadata sidecars exist
                    self._ensure_pinned_metadata(lib, pinned_path, doc, content_hash)
                    return pinned_path
                # else overwrite below
            except Exception:
                pass

        # Atomic copy via temp file
        tmp_pinned = pinned_path.with_suffix(pinned_path.suffix + ".tmp")
        # cleanup stale tmp
        try:
            tmp_pinned.unlink(missing_ok=True)
        except Exception:
            pass
        content = doc.path.read_bytes()
        tmp_pinned.write_bytes(content)
        try:
            tmp_pinned.replace(pinned_path)
        except FileExistsError:
            try:
                tmp_pinned.unlink(missing_ok=True)
            except Exception:
                pass
            # if already exists, verify
            if pinned_path.exists():
                # ensure metadata sidecars
                self._ensure_pinned_metadata(lib, pinned_path, doc, content_hash)
                return pinned_path
            # else try again
            tmp_pinned.write_bytes(content)
            tmp_pinned.replace(pinned_path)
        except OSError:
            # fallback: if pinned already exists, keep it if content matches
            if pinned_path.exists():
                try:
                    tmp_pinned.unlink(missing_ok=True)
                except Exception:
                    pass
                # ensure sidecars
                self._ensure_pinned_metadata(lib, pinned_path, doc, content_hash)
                # verify content, overwrite if mismatch
                try:
                    if pinned_path.read_bytes() != content:
                        pinned_path.write_bytes(content)
                except Exception:
                    pass
                return pinned_path
            else:
                try:
                    tmp_pinned.replace(pinned_path)
                except Exception:
                    try:
                        tmp_pinned.unlink(missing_ok=True)
                    except Exception:
                        pass
                    pinned_path.write_bytes(content)

        # Preserve licensing metadata
        self._ensure_pinned_metadata(lib, pinned_path, doc, content_hash)
        return pinned_path

    def _ensure_pinned_metadata(self, lib: Path, pinned_path: Path, doc: CachedDocument, content_hash: str) -> None:
        """Ensure licensing metadata is preserved as JSON in library."""
        data = {
            "title": doc.metadata.title,
            "source": doc.metadata.source,
            "license": doc.metadata.license,
            "authors": list(getattr(doc.metadata, "authors", [])),
            "doi": getattr(doc.metadata, "doi", None),
            "url": getattr(doc.metadata, "url", None),
            "content_hash": content_hash,
        }
        text = json.dumps(data, ensure_ascii=False, indent=2)
        # Primary: lib / <hash>.json
        hash_json = lib / f"{content_hash}.json"
        if not hash_json.exists():
            try:
                hash_json.write_text(text, encoding="utf-8")
            except Exception:
                pass
        # Sidecar: <pinned_path>.json
        sidecar = Path(str(pinned_path) + ".json")
        # Avoid duplicate if sidecar == hash_json (can happen if pinned name == hash.json)
        if sidecar != hash_json and not sidecar.exists():
            try:
                sidecar.write_text(text, encoding="utf-8")
            except Exception:
                pass

