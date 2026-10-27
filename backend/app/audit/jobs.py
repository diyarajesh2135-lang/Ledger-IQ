"""Background execution with persistent caching and duplicate-request protection.

Request flow for "audit this dataset":
  1. Compute the cache identity from every output-affecting input.
  2. If a completed run with that identity exists (and regeneration was not
     requested) return it — no checks re-run, no LLM calls.
  3. If an equivalent run is already queued/running, return that run.
     Guarded twice: an in-process lock, and a partial UNIQUE index in SQLite
     (so two worker processes cannot both start it either).
  4. Otherwise insert a queued run and execute it on a worker thread.
"""
from __future__ import annotations

import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, Callable, Dict, Optional, Tuple

from app.audit import store
from app.audit.engine import AuditEngine, change_reasons, compute_inputs
from app.config import Settings
from app.logging_config import get_logger
from app.services.llm_provider import LLMProvider, get_llm_provider

logger = get_logger(__name__)


class AuditJobs:
    def __init__(self, settings: Settings, provider_factory: Optional[Callable[[], LLMProvider]] = None) -> None:
        self.settings = settings
        self.provider_factory = provider_factory or (lambda: get_llm_provider(settings))
        self.executor = ThreadPoolExecutor(max_workers=max(1, settings.AUDIT_WORKERS), thread_name_prefix="audit")
        self._lock = threading.Lock()
        self._futures: Dict[str, Future] = {}

    def submit(self, *, organization_id: str, dataset_id: str, options: Optional[Dict[str, Any]],
               requested_by: Optional[str], regenerate: bool = False, audit_id: Optional[str] = None) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        provider = self.provider_factory()
        cache_key, inputs = compute_inputs(self.settings, organization_id, dataset_id, options, provider, audit_id=audit_id)
        with self._lock:
            if not regenerate:
                cached = store.find_completed(self.settings, cache_key)
                if cached:
                    store.add_event(self.settings, cached["run_id"], "cache_hit", "Existing result reused for an identical request.",
                                    {"requested_by": requested_by})
                    logger.info("Audit cache hit: run=%s dataset=%s", cached["run_id"], dataset_id)
                    return cached, {"hit": True, "llm_called": False, "checks_rerun": False,
                                    "reason": "An identical audit already exists; the stored result was reused."}
            active = store.find_active(self.settings, cache_key)
            if active:
                return active, {"hit": False, "joined": True, "reason": "An identical audit is already running; following it."}
            previous = (store.latest_for_audit(self.settings, organization_id, audit_id, completed_only=True) if audit_id
                        else store.latest_for_dataset(self.settings, organization_id, dataset_id, completed_only=True))
            reasons = change_reasons(previous["inputs"] if previous else None, inputs)
            try:
                run = store.create_run(self.settings, organization_id=organization_id, dataset_id=dataset_id,
                                       cache_key=cache_key, inputs=inputs, requested_by=requested_by, audit_id=audit_id)
            except store.DuplicateActiveRun:
                active = store.find_active(self.settings, cache_key)
                if active:
                    return active, {"hit": False, "joined": True, "reason": "An identical audit is already running; following it."}
                raise
            if regenerate:
                reason = "Regenerated on request."
            elif reasons:
                reason = "Re-run because " + ", ".join(reasons) + "."
            elif previous is None:
                reason = "First run of this audit." if audit_id else "First audit of this dataset with these settings."
            else:
                reason = "No stored result matched these settings."
            store.add_event(self.settings, run["run_id"], "cache_miss", reason)
            engine = AuditEngine(self.settings, provider)
            self._futures[run["run_id"]] = self.executor.submit(engine.execute, run["run_id"])
            return run, {"hit": False, "llm_called": provider.available, "checks_rerun": True, "reason": reason, "changes": reasons}

    def wait(self, run_id: str, timeout: float = 120.0) -> Optional[Dict[str, Any]]:
        future = self._futures.get(run_id)
        if future is not None:
            future.result(timeout=timeout)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            run = store.get_run(self.settings, run_id)
            if run and run["status"] in ("completed", "failed"):
                return run
            time.sleep(0.05)
        return store.get_run(self.settings, run_id)

    def shutdown(self) -> None:
        self.executor.shutdown(wait=True, cancel_futures=False)


_jobs: Optional[AuditJobs] = None
_jobs_lock = threading.Lock()


def get_jobs(settings: Settings) -> AuditJobs:
    global _jobs
    with _jobs_lock:
        if _jobs is None or _jobs.settings is not settings:
            _jobs = AuditJobs(settings)
        return _jobs


def set_jobs(jobs: Optional[AuditJobs]) -> None:
    """Replace the process-wide job runner (used by tests to inject a mock LLM)."""
    global _jobs
    with _jobs_lock:
        _jobs = jobs
