"""Explicit shared State, actions, observations and execution limits."""
from dataclasses import dataclass, field
from enum import Enum
from time import monotonic
from typing import Any, Callable
from uuid import uuid4


class Phase(str, Enum):
    PREPARE='prepare'
    DECIDE='decide'
    EXECUTE='execute'
    OBSERVE='observe'
    VALIDATE='validate'
    FINISH='finish'


class ToolName(str, Enum):
    INVENTORY='inventory_read'
    RECIPES='recipe_recommend'
    BUDGET='budget_read'
    INGREDIENTS='ingredient_lookup'
    COMMERCE='commerce_request'


@dataclass(frozen=True)
class RecipeClarification:
    """Reconstructed from scoped existing messages, not a new persistence store."""
    source_message: str | None
    requested_inputs: tuple[str, ...]
    question: str
    previous_unrecognized: tuple[str, ...] = ()
    notice: str = ''


@dataclass(frozen=True)
class RequestContext:
    # Created by authenticated server adapters, never by LLM arguments.
    user_id: str | None
    fridge_id: str | None
    entrypoint: str
    conversation_id: int | None = None


@dataclass(frozen=True)
class Limits:
    max_tool_calls: int = 4
    max_decisions: int = 4
    retries_per_tool: int = 1
    seconds: float = 85


@dataclass
class Action:
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    reason: str = 'policy'


@dataclass
class Observation:
    tool: ToolName
    status: str  # ok / empty / needs_input / error
    data: Any = None
    error_code: str | None = None
    retryable: bool = False
    validated: bool = False
    error: Any = field(default=None, repr=False)


@dataclass
class AgentState:
    context: RequestContext
    message: str
    required_tools: tuple[ToolName, ...]
    limits: Limits = field(default_factory=Limits)
    run_id: str = field(default_factory=lambda: str(uuid4()))
    phase: Phase = Phase.PREPARE
    constraints: dict[str, Any] = field(default_factory=dict)
    intent: str | None = None
    effective_message: str | None = None
    pending_clarification: RecipeClarification | None = None
    required_ingredient_inputs: tuple[str, ...] = ()
    required_ingredient_names: tuple[str, ...] = ()
    required_ingredient_ids: tuple[str, ...] | None = None
    actual_inventory_names: tuple[str, ...] = ()
    search_input_names: tuple[str, ...] = ()  # Input names only; SQL owns ID union.
    missing_fields: tuple[str, ...] = ()
    unrecognized_inputs: tuple[str, ...] = ()
    unrecognized_requested_inputs: tuple[str, ...] = ()
    ambiguous_requested_inputs: tuple[str, ...] = ()
    validated_arguments: dict[str, Any] | None = None
    action: Action | None = None
    observations: list[Observation] = field(default_factory=list)
    results: dict[ToolName, Any] = field(default_factory=dict)
    attempts: dict[ToolName, int] = field(default_factory=dict)
    trace: list[dict] = field(default_factory=list)
    decision_count: int = 0
    tool_count: int = 0
    started: float = field(default_factory=monotonic)
    stop_reason: str | None = None
    error: dict | None = None
    final_response: Any = None
    clarification: str | None = None
    decision_engine: str = 'rule'
    cancelled: Callable[[], bool] = field(default=lambda: False, repr=False)

    @property
    def pending(self):
        return tuple(name for name in self.required_tools if name not in self.results)

    @property
    def remaining_seconds(self):
        return max(0.0,self.limits.seconds-(monotonic()-self.started))

    def record(self, **event):
        # No raw messages, inventory, account IDs, credentials or hidden reasoning.
        self.trace.append({'node':self.phase.value, **event})


class AgentFailure(Exception):
    def __init__(self, message, status=503, code='AGENT_UNAVAILABLE'):
        super().__init__(message)
        self.message,self.status,self.code=message,status,code
