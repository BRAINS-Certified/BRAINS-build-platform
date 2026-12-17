"""Pydantic models for all .brains-build/ state files."""
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class Autonomy(str, Enum):
    MANUAL = "manual"
    REVIEW_ON_COMPLETE = "review-on-complete"
    AUTO = "auto"


class WPState(str, Enum):
    DEFINED = "defined"
    DISPATCHED = "dispatched"
    IN_REVIEW = "in_review"
    DONE = "done"
    BLOCKED = "blocked"

    def is_terminal_state(self) -> bool:
        """True if no further dispatch flow applies (DONE or BLOCKED).

        DONE = success terminal. BLOCKED = requires human intervention to
        re-enter the dispatch flow. Other states are mid-flow.
        """
        return self in (WPState.DONE, WPState.BLOCKED)


class WPTier(int, Enum):
    ONE = 1
    TWO = 2


class WPHistoryEvent(BaseModel):
    at: str  # ISO-8601
    by: str  # persona id or user:<name>
    event: str
    # The state this event moved the WP to (state changes only; None for
    # edits and for history written by versions before WP-0081 rework 2).
    # Lets gate_status tell a round-starting state change (dispatched, a
    # send-back to defined, or blocked) from one that is not (done, or an
    # in-review change), even when the matching ledger record is missing.
    to: str | None = None
    # The ledger's own head seq at the moment this event was written, taken
    # inside the same lock as `at` (state.py). Verdicts are ranked against
    # this, not against `at`, so a stepped-back clock or a same-second verdict
    # cannot revive a stale approval: seq only ever moves forward. None for
    # edits and for history written before WP-0081 rework 2.
    seq_hint: int | None = None


class WorkPackage(BaseModel):
    id: str
    title: str
    workstream: str
    deliverable_id: str
    tier: WPTier
    executor_persona: str
    spec: str
    spec_files: list[str] = Field(default_factory=list)
    acceptance: list[str]
    depends_on: list[str] = Field(default_factory=list)
    consult: list[str] = Field(default_factory=list)
    state: WPState
    autonomy: Autonomy = Autonomy.MANUAL
    # Governance fields (v0.2). All optional so v0.1 state files still load.
    risk: Literal["low", "medium", "high"] = "low"
    # Free tags that switch on extra gates: auth, data, pii, payments, deps,
    # infra, secrets, ai, ui. See build_platform.gates.SENSITIVE_GATES.
    sensitive: list[str] = Field(default_factory=list)
    # Lifecycle phase this work belongs to (see build_platform.lifecycle).
    phase: str = "build"
    # Extra gates to require on top of the ones policy derives.
    gates: list[str] = Field(default_factory=list)
    # A named person must record a go-ahead before this WP can be dispatched.
    approve_before_start: bool = False
    created_by: str
    created_at: str  # ISO-8601
    history: list[WPHistoryEvent] = Field(default_factory=list)
    # Count of failed execution attempts: tier-1 dispatch errors, code-review
    # rejects and request-changes, failed applies, failed tests, and manual
    # transitions flagged --failure (QA fail). Not incremented by --retier,
    # which re-classifies the WP rather than recording a failed attempt.
    # Defaults to 0 so WPs written before this field validate unchanged.
    failures: int = 0

    def needs_debug_escalation(self) -> bool:
        """True once repeated failure means the problem is not the one being solved.

        Two failures is the Debug SME's trigger. A WP already assigned to the
        Debug SME cannot escalate to itself.
        """
        return (
            self.failures >= DEBUG_ESCALATION_THRESHOLD
            and self.executor_persona != DEBUG_PERSONA
        )

    def debug_escalation_notice(self, *, extra: str = "") -> str:
        """One-line instruction for the caller when escalation is due.

        ``extra`` is inserted before the command so the copy-pasteable
        re-assignment stays last, unbroken by trailing prose.
        """
        tail = f" {extra}" if extra else ""
        return (
            f"{self.id} has failed {self.failures} times under "
            f"{self.executor_persona}. Hand it to {DEBUG_PERSONA} for diagnosis "
            f"rather than dispatching a further attempt.{tail} Re-assign with: "
            f"python -m build_platform.cli.package_edit --wp {self.id} "
            f"--executor {DEBUG_PERSONA}"
        )


DEBUG_PERSONA = "build-debug-sme"
DEBUG_ESCALATION_THRESHOLD = 2


class Deliverable(BaseModel):
    id: str
    title: str
    why: str
    acceptance: list[str] = Field(min_length=1)
    sequence: int
    state: Literal["not_started", "in_progress", "acceptance_review", "done"]


class Workstream(BaseModel):
    id: str
    owner_persona: str
    review_persona: str
    description: str


class Project(BaseModel):
    name: str
    mission: str
    stack: list[str]
    constraints: list[str]
    # "local" — files are canonical (v1 default).
    # "github" — files are still canonical for writes; GitHub is a one-way mirror (v2.5).
    # Future "github-canonical" would mean GitHub is source of truth.
    ground_truth: Literal["local", "github"] = "local"
    created: str  # ISO-8601


class OllamaModels(BaseModel):
    tier1_default: str = "qwen2.5-coder:7b"
    summarizer: str = "llama3.2:3b"
    fallback: str = "qwen2.5-coder:7b"


class OllamaPreflight(BaseModel):
    require_running: bool = True
    auto_pull_missing: bool = False


class OllamaConfig(BaseModel):
    url: str = "http://localhost:11434"
    timeout_seconds: int = 300
    max_retries: int = 3  # transient network errors only; HTTP error codes not retried
    retry_backoff_base_seconds: float = 1.0  # backoff is base * 2**attempt
    models: OllamaModels = Field(default_factory=OllamaModels)
    preflight: OllamaPreflight = Field(default_factory=OllamaPreflight)


class ProjectConfig(BaseModel):
    test_command: str = "pytest"
    lint_command: str = "ruff check"
    # Glob patterns the scope check ignores: files a test or build run leaves
    # behind, which are not the executor's change.
    scope_ignore: list[str] = Field(default_factory=lambda: [
        "__pycache__/*", "*/__pycache__/*", "*.pyc", ".pytest_cache/*", ".coverage",
        "coverage/*", "node_modules/*", ".next/*", "dist/*", "build/*", "*.log",
    ])


class ScrumSchedule(BaseModel):
    """Optional cron reminder for the weekly scrum.

    Registered via the user's `schedule` skill (remote routine). Routines run
    in Claude's cloud and cannot read the local .brains-build/ directory — so
    this fires a PushNotification reminding the user to open Claude Code and
    run /build-scrum themselves. The PMO Lead pass still happens locally.
    """
    enabled: bool = False
    cron: str = "0 9 * * 1"  # 09:00 every Monday (5-field cron: M H DOM MON DOW)
    routine_id: str | None = None  # populated after the user creates the routine
    timezone: str = "UTC"


class GitHubMirrorConfig(BaseModel):
    """One-way push mirror to GitHub Issues + Milestones (v2.5).

    Disabled by default. Configure via `/build-mirror init --owner X --repo Y`.
    """
    enabled: bool = False
    owner: str | None = None
    repo: str | None = None
    label_prefix: str = "bbp:"  # namespace for platform-managed labels
    last_synced_at: str | None = None  # ISO-8601 of last successful push
    auto_push_on_state_change: bool = Field(
        default=False,
        description=(
            "If True, push_all runs synchronously after every update_wp_state call. "
            "Trade-off: slow pushes block state writes. Disable if latency is "
            "unacceptable; run /build-mirror push manually instead. "
            "Defaults False for back-compat — existing projects are unaffected."
        ),
    )


class Tier1Config(BaseModel):
    """Which engine does tier-1 (mechanical) work.

    ``subagent`` — a small Claude subagent (``build-mechanic``) spawned by the
    session. Works anywhere Claude Code runs; nothing else to install.
    ``local`` — a local model behind an Ollama-compatible endpoint (the
    ``ollama`` block). Free and private, but the server must be running.
    """
    engine: Literal["subagent", "local"] = "subagent"
    persona: str = "build-mechanic"
    model: str = "haiku"


class GovernanceConfig(BaseModel):
    """Gate enforcement and evidence settings."""
    # When True, a WP cannot reach `done` until every required gate has a
    # passing verdict in the ledger (or a logged override).
    enforce_gates: bool = True
    # Risk levels that need a named human approval before `done`.
    human_approval_risks: list[str] = Field(default_factory=lambda: ["high"])
    # A gate verdict from the persona that did the work is refused.
    separation_of_duties: bool = True
    # Frameworks the evidence pack reports coverage for.
    frameworks: list[str] = Field(default_factory=lambda: [
        "iso27001", "iso42001", "soc2", "essential8", "app", "nist-ai-rmf", "nist-ssdf",
    ])


class SupportSLA(BaseModel):
    """Response and resolution targets, in hours, per severity."""
    respond_hours: dict[str, float] = Field(default_factory=lambda: {
        "sev1": 1, "sev2": 4, "sev3": 24, "sev4": 72,
    })
    resolve_hours: dict[str, float] = Field(default_factory=lambda: {
        "sev1": 8, "sev2": 48, "sev3": 120, "sev4": 336,
    })


class SupportConfig(BaseModel):
    enabled: bool = False
    sla: SupportSLA = Field(default_factory=SupportSLA)
    # Customer-facing replies are drafts until a person approves them.
    replies_draft_only: bool = True


class Config(BaseModel):
    ollama: OllamaConfig = Field(default_factory=OllamaConfig)
    project: ProjectConfig = Field(default_factory=ProjectConfig)
    scrum_schedule: ScrumSchedule = Field(default_factory=ScrumSchedule)
    github: GitHubMirrorConfig = Field(default_factory=GitHubMirrorConfig)
    profile: str = "standard"
    tier1: Tier1Config = Field(default_factory=Tier1Config)
    governance: GovernanceConfig = Field(default_factory=GovernanceConfig)
    support: SupportConfig = Field(default_factory=SupportConfig)

    @model_validator(mode="before")
    @classmethod
    def _legacy_defaults(cls, data):
        """Keep v0.1 projects behaving as they did.

        A config written before v0.2 has an ``ollama`` block and no ``tier1``
        or ``governance`` block. Those projects keep the local engine and are
        not suddenly gate-enforced; ``govern enable`` opts them in.
        """
        if isinstance(data, dict):
            data = dict(data)
            if "tier1" not in data and "ollama" in data:
                data["tier1"] = {"engine": "local"}
            if "governance" not in data and "ollama" in data and "profile" not in data:
                data["governance"] = {"enforce_gates": False}
        return data
