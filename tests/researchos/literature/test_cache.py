"""TDD RED phase for Plan06 Task2 — content-addressed cache and project pinning.

Covers brief verbatim plus additional edges:
- deduplicates content and pins an explicit project copy (with inside, stable, licensing checks)
- put with different content gives different hash
- get retrieves correct content and metadata
- pin with nonexistent hash raises
- pin with outside library path raises (must be inside .researchos/library)
- pin is idempotent
- cache root is global configurable
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from researchos.literature.cache import CachedDocument, DocumentCache, DocumentMetadata


def metadata(title: str, license: str = "cc-by-4.0", source: str = "arxiv") -> DocumentMetadata:
    """Helper to create DocumentMetadata for tests."""
    return DocumentMetadata(title=title, source=source, license=license)


# --- Verbatim snippet from brief plus extended checks ---


def test_cache_deduplicates_content_and_pins_an_explicit_project_copy(tmp_path: Path) -> None:
    cache = DocumentCache(tmp_path / "cache")
    first = cache.put(b"paper", metadata("a.pdf"))
    second = cache.put(b"paper", metadata("b.pdf"))
    pinned = cache.pin(first.content_hash, tmp_path / "repo/.researchos/library")
    # core brief assertions
    assert first.content_hash == second.content_hash
    assert pinned.read_bytes() == b"paper"
    # additional: pinned path inside project_library
    lib = tmp_path / "repo/.researchos/library"
    # pathlib is_relative_to available on py311
    try:
        assert pinned.is_relative_to(lib)
    except AttributeError:
        assert str(pinned).startswith(str(lib))
    # pinned path inside library and exists
    assert pinned.exists()
    assert pinned.parent == lib or str(pinned).startswith(str(lib))
    # stable filename derived from title/hash: should contain hash substring and title-derived part
    # implementation uses hash prefix and sanitized title, so check both
    assert first.content_hash[:8] in pinned.name or first.content_hash in pinned.name
    # title a.pdf sanitized should appear (a.pdf -> a.pdf or a_pdf)
    assert "a.pdf" in pinned.name or "a_pdf" in pinned.name or "a" in pinned.name
    # licensing metadata preserved: cache get still has license, and pinned sidecar json contains license
    cached = cache.get(first.content_hash)
    assert cached.metadata.license == "cc-by-4.0"
    # check that library contains a json with licensing metadata
    lib_files = list(lib.rglob("*.json"))
    # if implementation preserves licensing via json, at least one should contain license
    if lib_files:
        found = any("cc-by-4.0" in p.read_text(encoding="utf-8") for p in lib_files)
        assert found, f"licensing metadata not found in pinned jsons: {lib_files}"
    # also ensure pinned content still correct after second put deduplication
    assert second.content_hash == first.content_hash


def test_cache_put_different_content_gives_different_hash(tmp_path: Path) -> None:
    cache = DocumentCache(tmp_path / "cache")
    first = cache.put(b"paper1", metadata("a.pdf"))
    second = cache.put(b"paper2", metadata("b.pdf"))
    assert first.content_hash != second.content_hash
    # also verify SHA256 is used (known hash for b"paper")
    import hashlib

    expected = hashlib.sha256(b"paper1").hexdigest()
    assert first.content_hash == expected


def test_cache_get_retrieves_correct_content_and_metadata(tmp_path: Path) -> None:
    cache = DocumentCache(tmp_path / "cache")
    data = b"hello world"
    meta = metadata("hello.pdf", license="mit", source="pubmed")
    put_doc = cache.put(data, meta)
    gotten = cache.get(put_doc.content_hash)
    assert isinstance(gotten, CachedDocument)
    assert gotten.content_hash == put_doc.content_hash
    # path should exist and contain correct bytes
    assert gotten.path.exists()
    assert gotten.path.read_bytes() == data
    # metadata should match
    assert gotten.metadata.title == "hello.pdf"
    assert gotten.metadata.license == "mit"
    assert gotten.metadata.source == "pubmed"


def test_cache_pin_nonexistent_hash_raises(tmp_path: Path) -> None:
    cache = DocumentCache(tmp_path / "cache")
    # need at least one valid put to ensure cache exists
    cache.put(b"paper", metadata("a.pdf"))
    with pytest.raises((FileNotFoundError, KeyError, ValueError)):
        cache.pin("deadbeef" * 8, tmp_path / "repo/.researchos/library")
    with pytest.raises((FileNotFoundError, KeyError, ValueError)):
        cache.pin("0" * 64, tmp_path / "repo/.researchos/library")


def test_cache_pin_outside_library_path_raises(tmp_path: Path) -> None:
    cache = DocumentCache(tmp_path / "cache")
    doc = cache.put(b"paper", metadata("a.pdf"))
    # outside: missing .researchos
    with pytest.raises((ValueError, FileNotFoundError)):
        cache.pin(doc.content_hash, tmp_path / "outside")
    # outside: missing library suffix
    with pytest.raises((ValueError, FileNotFoundError)):
        cache.pin(doc.content_hash, tmp_path / "repo/.researchos/other")
    # outside: library without .researchos
    with pytest.raises((ValueError, FileNotFoundError)):
        cache.pin(doc.content_hash, tmp_path / "repo/library")
    # outside: unrelated path
    with pytest.raises((ValueError, FileNotFoundError)):
        cache.pin(doc.content_hash, tmp_path / "repo/.researchos")
    # also test traversal attempt via library path that is correct but ensure pinned stays inside
    # valid path should succeed
    lib = tmp_path / "repo/.researchos/library"
    pinned = cache.pin(doc.content_hash, lib)
    assert pinned.exists()


def test_cache_pin_is_idempotent(tmp_path: Path) -> None:
    cache = DocumentCache(tmp_path / "cache")
    doc = cache.put(b"paper", metadata("a.pdf"))
    lib = tmp_path / "repo/.researchos/library"
    first_pin = cache.pin(doc.content_hash, lib)
    second_pin = cache.pin(doc.content_hash, lib)
    assert first_pin == second_pin
    assert first_pin.read_bytes() == b"paper"
    assert second_pin.read_bytes() == b"paper"
    # pinning again should not duplicate or change content
    assert first_pin.exists()
    # ensure only one blob copy or at least stable
    assert first_pin.read_bytes() == second_pin.read_bytes()


def test_cache_root_is_global_configurable(tmp_path: Path) -> None:
    cache1 = DocumentCache(tmp_path / "cache1")
    cache2 = DocumentCache(tmp_path / "cache2")
    doc1 = cache1.put(b"paper", metadata("a.pdf"))
    # cache2 should not see doc1
    with pytest.raises((FileNotFoundError, KeyError, ValueError)):
        cache2.get(doc1.content_hash)
    # put same content in cache2 gives same hash but isolated storage
    doc2 = cache2.put(b"paper", metadata("a.pdf"))
    assert doc1.content_hash == doc2.content_hash
    assert doc1.path != doc2.path
    assert str(doc1.path).startswith(str(tmp_path / "cache1"))
    assert str(doc2.path).startswith(str(tmp_path / "cache2"))
    # each cache's blob exists in its own root
    assert doc1.path.exists()
    assert doc2.path.exists()
    # also verify that different roots are configurable and don't interfere
    cache1_second = cache1.put(b"other", metadata("other.pdf"))
    with pytest.raises((FileNotFoundError, KeyError, ValueError)):
        cache2.get(cache1_second.content_hash)


def test_cache_pin_stable_filename_derived_from_title_and_hash(tmp_path: Path) -> None:
    cache = DocumentCache(tmp_path / "cache")
    meta = DocumentMetadata(title="My Paper: An Analysis.pdf", source="arxiv", license="cc-by-4.0")
    doc = cache.put(b"content", meta)
    lib = tmp_path / "repo/.researchos/library"
    pinned = cache.pin(doc.content_hash, lib)
    # stable filename should contain hash substring
    assert doc.content_hash[:8] in pinned.name or doc.content_hash in pinned.name
    # sanitized title should appear (My Paper -> My_Paper)
    # check that at least part of sanitized title appears
    assert "My" in pinned.name or "My_Paper" in pinned.name or "Analysis" in pinned.name
    # second pin returns same path (stability)
    pinned2 = cache.pin(doc.content_hash, lib)
    assert pinned == pinned2
    # pin with same hash but different title via second put (deduplicated) should still be stable to first title
    # because metadata is deduplicated, second put with b"content" and title "Other.pdf" should keep first title's stable name
    second = cache.put(b"content", DocumentMetadata(title="Other.pdf", source="arxiv", license="cc-by-4.0"))
    assert second.content_hash == doc.content_hash
    pinned3 = cache.pin(second.content_hash, lib)
    assert pinned3 == pinned  # stable, not changed to Other.pdf


def test_cache_preserves_licensing_metadata(tmp_path: Path) -> None:
    cache = DocumentCache(tmp_path / "cache")
    meta = DocumentMetadata(title="paper.pdf", source="arxiv", license="cc-by-nc-4.0")
    doc = cache.put(b"paper", meta)
    gotten = cache.get(doc.content_hash)
    assert gotten.metadata.license == "cc-by-nc-4.0"
    lib = tmp_path / "repo/.researchos/library"
    pinned = cache.pin(doc.content_hash, lib)
    assert pinned.exists()
    # licensing preserved in pinned sidecar json
    # look for any json in library containing license
    json_files = list(lib.rglob("*.json"))
    assert len(json_files) >= 1, "pin should create a metadata json alongside pinned file"
    found = False
    for jf in json_files:
        try:
            text = jf.read_text(encoding="utf-8")
            if "cc-by-nc-4.0" in text:
                found = True
                # also verify json is valid and contains title
                data = json.loads(text)
                assert data.get("license") == "cc-by-nc-4.0" or "cc-by-nc-4.0" in str(data)
                break
        except Exception:
            continue
    assert found, "licensing metadata not preserved in pinned copy"


def test_cache_safe_path_handling_prevents_traversal(tmp_path: Path) -> None:
    cache = DocumentCache(tmp_path / "cache")
    # title with path traversal should be sanitized and not escape library
    malicious_meta = DocumentMetadata(title="../../evil.pdf", source="arxiv", license="cc-by-4.0")
    doc = cache.put(b"evil content", malicious_meta)
    lib = tmp_path / "repo/.researchos/library"
    pinned = cache.pin(doc.content_hash, lib)
    # pinned must still be inside lib, not outside
    try:
        assert pinned.is_relative_to(lib)
    except AttributeError:
        assert str(pinned.resolve()).startswith(str(lib.resolve()))
    assert pinned.exists()
    assert pinned.read_bytes() == b"evil content"
    # also ensure that even with slashes in title, filename is sanitized
    assert ".." not in pinned.name
    assert "/" not in pinned.name
    assert "\\" not in pinned.name
