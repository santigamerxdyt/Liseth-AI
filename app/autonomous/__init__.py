"""
LISETH 3.0 — Autonomous Core Package.
Integrates event-driven initiative, persistent goals, planning, task scheduling,
on-demand specialized agents, evolutionary memory, self-diagnostics, dynamic skills,
work companion mode, proactive notifications, autonomy levels, permissions, and budgets
directly into Liseth's existing FastAPI backend.
"""
from app.autonomous.store import AutonomousStore
from app.autonomous.security import (
    AutonomyLevel,
    Permission,
    PermissionDecision,
    SecurityPermissionManager,
    BudgetManager,
    sanitize_untrusted_content,
)
from app.autonomous.goals import GoalManager
from app.autonomous.events import EventManager
from app.autonomous.planner import DecisionEngine, AutonomousPlanner
from app.autonomous.scheduler import TaskScheduler, TaskState
from app.autonomous.agents import AgentRegistry
from app.autonomous.evolution import (
    EvolutionaryMemory,
    SelfDiagnostics,
    SkillsManager,
    WorkCompanion,
    NotificationManager,
)
from app.autonomous.core import AutonomousCore, autonomous_core

__all__ = [
    "AutonomousStore",
    "AutonomyLevel",
    "Permission",
    "PermissionDecision",
    "SecurityPermissionManager",
    "BudgetManager",
    "sanitize_untrusted_content",
    "GoalManager",
    "EventManager",
    "DecisionEngine",
    "AutonomousPlanner",
    "TaskScheduler",
    "TaskState",
    "AgentRegistry",
    "EvolutionaryMemory",
    "SelfDiagnostics",
    "SkillsManager",
    "WorkCompanion",
    "NotificationManager",
    "AutonomousCore",
    "autonomous_core",
]
