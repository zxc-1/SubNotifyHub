"""Checkpoints of a subscription run, resolved to the phases of the attempt being executed."""

from __future__ import annotations

from dataclasses import asdict

from domain.media_workflows.library import EpisodeKey
from services.media_workflows.jobs.registry import JobExecution
from services.media_workflows.subscriptions.checkpoints import subscription_step_key

_POLL_MS = 5_000


def _episode_set(rows: list[dict]) -> frozenset[EpisodeKey]:
    return frozenset(EpisodeKey(**item) for item in rows)


def _episodes(episodes) -> list[dict]:
    return [asdict(item) for item in sorted(episodes, key=lambda item: (item.season, item.episode))]


def _wanted_files(satisfying, wanted) -> dict[str, dict]:
    return {source["file_id"]: source for episode, source in satisfying.items() if episode in wanted}


def attempt_phase(execution: JobExecution, name: str) -> str:
    return subscription_step_key(name, execution.claim.attempt_no, execution.job["input"])


def saved_steps(execution: JobExecution) -> dict[str, dict]:
    steps = {step["key"]: step["checkpoint"] for step in execution.job["steps"]}
    if reconciled := steps.get("select.reconciled"):
        steps["select"] = reconciled
    _latest_attempt_selection(steps, execution.claim.attempt_no)
    selected = steps.get("select", {})
    if selected.get("attempt_no", 1) < execution.claim.attempt_no and not selected.get("unlock_pending"):
        _retire_earlier_selection(steps, selected, execution.claim.attempt_no)
    _current_attempt_phases(steps, execution)
    _inventory_review_selection(steps, execution)
    return steps


def _latest_attempt_selection(steps: dict, attempt_no: int) -> None:
    for attempt in range(2, attempt_no + 1):
        for phase in ("search", "select", "select.reconciled"):
            if value := steps.get(f"{phase}.{attempt}"):
                steps["select" if phase == "select.reconciled" else phase] = value


def _retire_earlier_selection(steps: dict, selected: dict, attempt_no: int) -> None:
    """Drop a selection made by an earlier attempt; keep it as ``previous_selection`` when its search was complete."""
    steps.pop("select", None)
    search = selected.get("search", {})
    if search.get("search_status") == "success" and search.get("selection_status") == "complete" and not search.get("truncated"):
        if "missing" not in selected:
            # Older selections only prove coverage for their frozen candidates.
            prior_key = subscription_step_key("inventory", selected.get("attempt_no", 1), {})
            covered = {ep for candidate in selected.get("candidates", []) for ep in _episode_set(candidate["source"]["evidence"]["episodes"])}
            selected = {**selected, "missing": _episodes(covered - _episode_set(steps.get(prior_key, {}).get("verified", [])))}
        steps["previous_selection"] = selected
    saved_search = steps.get("search", {})
    discovery = saved_search.get("discovery", {})
    if saved_search.get("attempt_no", 1) < attempt_no and (discovery.get("status") != "success" or discovery.get("truncated")):
        steps.pop("search", None)


def _current_attempt_phases(steps: dict, execution: JobExecution) -> None:
    for phase in ("inventory", "acquire", "organize", "verify", "strm", "finalize"):
        current = attempt_phase(execution, phase)
        if current != phase:
            if current in steps:
                steps[phase] = steps[current]
            else:
                steps.pop(phase, None)


def _inventory_review_selection(steps: dict, execution: JobExecution) -> None:
    """While this attempt's inventory is under review, use the selection this attempt recorded."""
    review = execution.job["input"].get("inventory_review") or {}
    if review.get("attempt_no") == execution.claim.attempt_no:
        steps.pop("select", None)
        for phase in ("select", "select.reconciled"):
            if selected := steps.get(attempt_phase(execution, phase)):
                steps["select"] = selected
