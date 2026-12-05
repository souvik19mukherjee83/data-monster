"""Cleaning actions, plans, and execution.

Typical flow::

    profile = profile_frame(frame, "customers")
    plan = plan_cleaning(profile, frame)
    result = apply_plan(frame, plan, approved={action.id for action in plan.pending_approval()})
"""

from data_monster.cleaning.actions import CleaningResult, apply_action, apply_plan
from data_monster.cleaning.models import (
    ActionKind,
    ActionOutcome,
    CleaningAction,
    CleaningPlan,
    OutcomeStatus,
    RiskLevel,
)
from data_monster.cleaning.planner import plan_cleaning

__all__ = [
    "ActionKind",
    "ActionOutcome",
    "CleaningAction",
    "CleaningPlan",
    "CleaningResult",
    "OutcomeStatus",
    "RiskLevel",
    "apply_action",
    "apply_plan",
    "plan_cleaning",
]
