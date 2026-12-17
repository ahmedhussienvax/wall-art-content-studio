"""Stable diagnostic codes, typed error categories, and structured blocker models."""

class WorkflowError(Exception):
    """Base exception for all workflow operations with structured diagnostic fields."""
    def __init__(self, message, code="invalid-request", status=400, diagnostic_code=None,
                 stage="system", actor="agent", category="agent_work", next_action=None, identity=None, remedy=None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status
        self.diagnostic_code = diagnostic_code or code.upper().replace("-", "_")
        self.stage = stage
        self.actor = actor
        self.category = category
        self.next_action = next_action or remedy
        self.remedy = remedy or next_action
        self.identity = identity

    def to_dict(self):
        return {
            "ok": False,
            "error": self.message,
            "code": self.code,
            "diagnostic_code": self.diagnostic_code,
            "status": self.status,
            "stage": self.stage,
            "actor": self.actor,
            "category": self.category,
            "next_action": self.next_action,
            "remedy": self.remedy,
            "identity": self.identity,
        }


class ConflictError(WorkflowError):
    def __init__(self, message, diagnostic_code="CONFLICT", stage="review", actor="owner",
                 category="stale_state", next_action=None, identity=None, remedy=None):
        super().__init__(
            message=message, code="conflict", status=409, diagnostic_code=diagnostic_code,
            stage=stage, actor=actor, category=category, next_action=next_action, identity=identity, remedy=remedy
        )


class EditorialConflictError(ConflictError, ValueError):
    """Typed article authority conflicts remain compatible with existing planner validation guards."""


class StaleReviewError(ConflictError):
    def __init__(self, message="The reviewed version has changed. Refresh and inspect before deciding.",
                 identity=None, next_action="Refresh review to inspect latest content_hash"):
        super().__init__(
            message=message, diagnostic_code="STALE_REVIEW", stage="review", actor="owner",
            category="stale_state", next_action=next_action, identity=identity
        )


class MutationLockedError(ConflictError):
    def __init__(self, message="Workflow is busy. Verify prior process stopped before retrying.",
                 next_action="Wait for active command to finish or check .workflow.lock",
                 diagnostic_code="MUTATION_LOCKED", stage="system", actor="system", **kwargs):
        super().__init__(
            message=message, diagnostic_code=diagnostic_code, stage=stage, actor=actor,
            category="stale_state", next_action=next_action, **kwargs
        )


class InvalidInputError(WorkflowError):
    def __init__(self, message, diagnostic_code="INVALID_INPUT", stage="system", actor="agent",
                 category="agent_work", next_action=None, identity=None, remedy=None):
        super().__init__(
            message=message, code="invalid-request", status=400, diagnostic_code=diagnostic_code,
            stage=stage, actor=actor, category=category, next_action=next_action, identity=identity, remedy=remedy
        )


class NotFoundError(WorkflowError):
    def __init__(self, message="Requested resource was not found.", diagnostic_code="NOT_FOUND",
                 stage="system", actor="agent", next_action=None, identity=None):
        super().__init__(
            message=message, code="not-found", status=404, diagnostic_code=diagnostic_code,
            stage=stage, actor=actor, category="agent_work", next_action=next_action, identity=identity
        )


class RuntimeLimitError(WorkflowError):
    def __init__(self, message="Configured runtime allowance exhausted.", diagnostic_code="USAGE_LIMIT_EXHAUSTED",
                 next_action="Review usage totals and increase allowance if authorized"):
        super().__init__(
            message=message, code="limit-exhausted", status=409, diagnostic_code=diagnostic_code,
            stage="runtime", actor="owner", category="runtime_limit", next_action=next_action
        )


class IntegrityFailureError(WorkflowError):
    def __init__(self, message="Integrity check failed on saved state.", diagnostic_code="INTEGRITY_FAILURE",
                 next_action="Inspect corrupt artifact and restore from verified snapshot"):
        super().__init__(
            message=message, code="conflict", status=409, diagnostic_code=diagnostic_code,
            stage="system", actor="agent", category="integrity_failure", next_action=next_action
        )


# Stable diagnostic codes specification
DIAGNOSTIC_DEFINITIONS = {
    "MISSING_COMPLETION_MARKER": {
        "stage": "intake", "severity": "blocker", "actor": "owner", "category": "owner_input",
        "next_action": "Finish copying batch files and run 'v2 automation complete <batch>'"
    },
    "MISSING_CLEAN_MASTER": {
        "stage": "source", "severity": "blocker", "actor": "owner", "category": "owner_input",
        "next_action": "Supply artwork-only clean masters in masters/ and run 'v2 sources <batch> --masters <dir>'"
    },
    "AMBIGUOUS_SOURCE_MAPPING": {
        "stage": "source", "severity": "blocker", "actor": "agent", "category": "agent_work",
        "next_action": "Provide explicit photo-to-master mapping pairs with 'v2 sources <batch> --masters <dir> --pairs <pairs.json>'"
    },
    "UNVERIFIED_PRODUCT_FACTS": {
        "stage": "product", "severity": "blocker", "actor": "owner", "category": "owner_input",
        "next_action": "Prepare and edit product facts draft, then run 'v2 facts submit <batch> <draft>'"
    },
    "INCOMPATIBLE_DIMENSIONS": {
        "stage": "product", "severity": "blocker", "actor": "owner", "category": "owner_input",
        "next_action": "Update product facts draft with supported sizes and submit"
    },
    "SOURCE_REVIEW_PENDING": {
        "stage": "source", "severity": "blocker", "actor": "owner", "category": "review",
        "next_action": "Record explicit source decision with 'v2 decide <batch> source <photo_sha256>'"
    },
    "PRODUCT_REVIEW_PENDING": {
        "stage": "product", "severity": "blocker", "actor": "owner", "category": "review",
        "next_action": "Record explicit product decision with 'v2 decide <batch> product <photo_sha256>'"
    },
    "CREATIVE_REVIEW_PENDING": {
        "stage": "creative", "severity": "blocker", "actor": "owner", "category": "review",
        "next_action": "Record explicit creative decision with 'v2 artistic decide <batch> candidate <candidate_id>'"
    },
    "TEMPLATE_REVIEW_PENDING": {
        "stage": "template", "severity": "blocker", "actor": "owner", "category": "review",
        "next_action": "Record explicit template decision with 'v2 wall decide <batch> templates <template_id>'"
    },
    "MOCKUP_REVIEW_PENDING": {
        "stage": "mockup", "severity": "blocker", "actor": "owner", "category": "review",
        "next_action": "Record explicit mockup decision with 'v2 wall decide <batch> mockups <candidate_id>'"
    },
    "UNSUBMITTED_LANGUAGE": {
        "stage": "article", "severity": "blocker", "actor": "agent", "category": "agent_work",
        "next_action": "Submit article edition with 'v2 articles submit <batch> <candidate_id> <template_id> --language <lang>'"
    },
    "LANGUAGE_REVIEW_PENDING": {
        "stage": "article", "severity": "blocker", "actor": "owner", "category": "review",
        "next_action": "Record explicit article decision with 'v2 articles decide <batch> <candidate_id> <template_id> <lang>'"
    },
    "STALE_SHARED_INPUTS": {
        "stage": "article", "severity": "blocker", "actor": "owner", "category": "stale_state",
        "next_action": "Inspect changed shared inputs, explicitly refresh the brief, then submit both affected language editions."
    },
    "BILINGUAL_APPROVAL_REQUIRED": {
        "stage": "article", "severity": "blocker", "actor": "owner", "category": "review",
        "next_action": "Inspect current upstream inputs and independently approve both exact submitted language editions before exporting."
    },
    "STALE_REVIEW": {
        "stage": "review", "severity": "blocker", "actor": "owner", "category": "stale_state",
        "next_action": "Refresh review to inspect latest content_hash before deciding"
    },
    "MUTATION_LOCKED": {
        "stage": "system", "severity": "blocker", "actor": "system", "category": "stale_state",
        "next_action": "Wait for active command to finish or check active locks"
    },
    "RUNTIME_DISABLED": {
        "stage": "runtime", "severity": "blocker", "actor": "owner", "category": "owner_input",
        "next_action": "Enable runtime and configure allowed model in work/v2/automation/config.json"
    },
    "PROBE_REQUIRED": {
        "stage": "runtime", "severity": "blocker", "actor": "owner", "category": "owner_input",
        "next_action": "Run bounded capability probe with 'v2 automation probe'"
    },
    "RESTORE_INCOMPLETE": {
        "stage": "migration", "severity": "blocker", "actor": "owner", "category": "integrity_failure",
        "next_action": "Complete workspace restore or inspect restore boundary"
    },
    "USAGE_LIMIT_EXHAUSTED": {
        "stage": "runtime", "severity": "blocker", "actor": "owner", "category": "runtime_limit",
        "next_action": "Review usage report and increase allowance if authorized by owner"
    },
    "PILOT_ACCEPTANCE_REQUIRED": {
        "stage": "pilot", "severity": "blocker", "actor": "owner", "category": "owner_input",
        "next_action": "Run 'v2 pilot <batch> --evidence <evidence.json>' with owner acceptance"
    },
    "INTEGRITY_FAILURE": {
        "stage": "system", "severity": "blocker", "actor": "agent", "category": "integrity_failure",
        "next_action": "Inspect corrupt artifact and restore from verified snapshot"
    },
    "INVALID_INPUT": {
        "stage": "system", "severity": "blocker", "actor": "agent", "category": "agent_work",
        "next_action": "Correct command arguments or draft payload according to schema"
    },
}


def classify_issue(text, default_stage="system"):
    """Classify free-text issue messages into stable structured blocker objects."""
    lower = text.lower()

    if "finish copying" in lower or "completion marker" in lower or "mark this batch complete" in lower:
        code = "MISSING_COMPLETION_MARKER"
    elif "clean master" in lower or "masters lack" in lower or "clean masters" in lower:
        code = "MISSING_CLEAN_MASTER"
    elif "no unique current photo/master" in lower or "ambiguous" in lower:
        code = "AMBIGUOUS_SOURCE_MAPPING"
    elif "unverified product" in lower or "unverified product records" in lower or ("unverified" in lower and ("fact" in lower or "product" in lower)):
        code = "UNVERIFIED_PRODUCT_FACTS"
    elif "unsupported by the reviewed product facts" in lower or "incompatible with reviewed" in lower or "unsupported print" in lower:
        code = "INCOMPATIBLE_DIMENSIONS"
    elif "needs a current exact-version approval" in lower:
        if "source" in lower:
            code = "SOURCE_REVIEW_PENDING"
        elif "product" in lower:
            code = "PRODUCT_REVIEW_PENDING"
        elif "creative" in lower or "artistic" in lower:
            code = "CREATIVE_REVIEW_PENDING"
        elif "template" in lower:
            code = "TEMPLATE_REVIEW_PENDING"
        elif "mockup" in lower:
            code = "MOCKUP_REVIEW_PENDING"
        elif "article" in lower or "arabic" in lower or "english" in lower or "edition" in lower:
            code = "LANGUAGE_REVIEW_PENDING"
        else:
            code = "SOURCE_REVIEW_PENDING"
    elif "unsubmitted" in lower or "draft needs submission" in lower:
        code = "UNSUBMITTED_LANGUAGE"
    elif "stale" in lower or "content hash changed" in lower or "version changed" in lower or "version has changed" in lower:
        code = "STALE_REVIEW"
    elif any(word.strip('.,:;') in ('busy', 'lock', 'locked') for word in lower.split()):
        code = "MUTATION_LOCKED"
    elif "runtime admission is disabled" in lower or "disabled by default" in lower:
        code = "RUNTIME_DISABLED"
    elif ("restor" in lower and "incomplete" in lower) or "restore evidence" in lower:
        code = "RESTORE_INCOMPLETE"
    elif "probe" in lower:
        code = "PROBE_REQUIRED"
    elif "allowance exhausted" in lower or "limit" in lower or ("cost" in lower and ("unavailable" in lower or "did not report" in lower)):
        code = "USAGE_LIMIT_EXHAUSTED"
    elif "pilot" in lower or "owner operating-scope acceptance" in lower:
        code = "PILOT_ACCEPTANCE_REQUIRED"
    elif "corrupt" in lower or "tampered" in lower:
        code = "INTEGRITY_FAILURE"
    else:
        code = "INVALID_INPUT"

    definition = DIAGNOSTIC_DEFINITIONS.get(code, {
        "stage": default_stage, "severity": "blocker", "actor": "owner", "category": "owner_input",
        "next_action": None
    })

    return {
        "code": code,
        "stage": definition["stage"],
        "severity": definition["severity"],
        "actor": definition["actor"],
        "category": definition["category"],
        "message": text,
        "explanation": text,
        "next_action": definition["next_action"],
    }
