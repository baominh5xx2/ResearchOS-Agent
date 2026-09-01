"""Federated search — Plan06 Task1.

Executes source searches concurrently with bounded timeouts,
captures per-source failures, then deduplicates successful candidates.
"""

from __future__ import annotations

import concurrent.futures
from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from researchos.literature.dedup import deduplicate
from researchos.literature.models import DocumentCandidate, SearchFailure, SearchReport


@runtime_checkable
class LiteratureSource(Protocol):
    """Protocol for literature sources.

    Each source must have a search(query) -> Sequence[DocumentCandidate]
    and an identifiable source name (attribute `source` or `name` or class name).
    """

    def search(self, query: str) -> Sequence[DocumentCandidate]:
        ...


def _source_name(adapter: object) -> str:
    for attr in ("source", "name"):
        val = getattr(adapter, attr, None)
        if isinstance(val, str) and val.strip():
            return val.strip()
    # Fallback to class name
    return adapter.__class__.__name__


class FederatedSearch:
    """Federates multiple literature sources.

    Args:
        adapters: sequence of LiteratureSource adapters.
    """

    def __init__(self, adapters: Sequence[LiteratureSource]) -> None:
        self._adapters = list(adapters)

    @property
    def adapters(self) -> list[LiteratureSource]:
        return list(self._adapters)

    def search(self, query: str) -> SearchReport:
        """Search all adapters concurrently, collect successes and failures, deduplicate.

        Each adapter is executed in a separate thread with a 5s timeout.
        Exceptions are captured as SearchFailure; successful candidates are
        deduplicated via researchos.literature.dedup.deduplicate.

        Args:
            query: search query string

        Returns:
            SearchReport with deduplicated documents and per-source failures.
        """
        if not self._adapters:
            return SearchReport(documents=[], failures=[])

        failures: list[SearchFailure] = []
        all_candidates: list[DocumentCandidate] = []

        # Use ThreadPoolExecutor with bounded timeout per adapter
        # max_workers = number of adapters to allow full parallelism
        # Manual executor lifecycle with wait+shutdown(wait=False) to avoid
        # blocking on slow threads after timeout (review finding: with block
        # waited 6s for fast+slow instead of 5s). Python 3.9+ cancel_futures
        # ensures queued futures are cancelled without blocking.
        executor = concurrent.futures.ThreadPoolExecutor(max_workers=len(self._adapters))
        try:
            future_to_adapter = {
                executor.submit(adapter.search, query): adapter for adapter in self._adapters
            }
            # Wait up to 5s from submission for all sources concurrently.
            # This enforces per-source 5s budget from start, not sequential
            # per-future timeout that would drift with iteration order.
            done, not_done = concurrent.futures.wait(
                future_to_adapter.keys(),
                timeout=5,
                return_when=concurrent.futures.ALL_COMPLETED,
            )
            # Not-done futures exceeded 5s budget → synthesize timeout failure
            # Iterate in adapter insertion order so failures are deterministic
            for future, adapter in future_to_adapter.items():
                if future not in not_done:
                    continue
                name = _source_name(adapter)
                exc: BaseException = concurrent.futures.TimeoutError(f"timeout after 5s: {query}")
                # Best-effort cancel; running threads continue but we don't wait
                try:
                    future.cancel()
                except Exception:
                    pass
                # Ensure error is never empty (str(TimeoutError()) == "")
                failures.append(
                    SearchFailure(source=name, error=f"timeout after 5s: {query}", exception=exc)
                )
            # Collect candidates in adapter order — deterministic first-wins for deduplicate.
            # `done` is an unordered set; iterating it directly breaks determinism
            # (e.g. arxiv vs crossref race). Walk insertion order instead.
            for future, adapter in future_to_adapter.items():
                if future not in done:
                    continue
                name = _source_name(adapter)
                try:
                    result = future.result()
                    if result:
                        # Extend with candidates; ensure they are DocumentCandidate
                        all_candidates.extend(list(result))
                except BaseException as exc:  # noqa: BLE001 - capture all source failures
                    # Include timeouts and any exception; ensure error not empty
                    # str(TimeoutError()) == "" loses diagnostic (review Major)
                    err = str(exc).strip()
                    if isinstance(exc, TimeoutError):
                        if err:
                            err = f"timeout: {type(exc).__name__}: {err}"
                        else:
                            err = f"timeout after 5s: {query}"
                    elif not err:
                        err = f"{type(exc).__name__}: timeout after 5s: {query}"
                        if not err.strip():
                            err = type(exc).__name__
                    failures.append(SearchFailure(source=name, error=err, exception=exc))
        finally:
            try:
                executor.shutdown(wait=False, cancel_futures=True)
            except TypeError:
                # Python <3.9 without cancel_futures
                executor.shutdown(wait=False)

        deduped = deduplicate(all_candidates)
        return SearchReport(documents=deduped, failures=failures)
