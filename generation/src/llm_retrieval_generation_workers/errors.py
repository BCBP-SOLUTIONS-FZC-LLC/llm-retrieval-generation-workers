"""Error type codes and the fixed, content-free messages (LLD §4.4, WS-11). Standard library only.

An engine exception can carry text and Temporal writes an activity failure to history, which purge
and erasure do not reach. So every failure that leaves an activity is
``ApplicationError(type=<code>, message=<fixed text>)``: no details, no chaining.

Replay safety: pure data. Security: the message table is the only text that can enter history.
"""

from __future__ import annotations

ERR_SCOPE_REVOKED = "ScopeRevoked"
ERR_RESIDENCY = "ResidencyDenied"
ERR_SCHEMA = "SchemaViolation"
ERR_NOTHING_TO_MINT = "NothingToMint"
ERR_INFERENCE = "InferenceUnavailable"
ERR_STORE = "StoreUnwritable"
ERR_INTERNAL = "Internal"
# engine 1.3.x: what IAM and the Domain Profile Service said (rag.engine errors)
ERR_IAM_UNAVAILABLE = "IamUnavailable"  # retry: never read as "not a member"
ERR_IAM_REFUSED = "IamRefused"  # a contract or configuration fault: no retry, alert
ERR_TENANT_SUSPENDED = "TenantAccessSuspended"  # resumable; the workflow waits it out (see tuning)
ERR_TENANT_INACTIVE = "TenantInactive"  # trial_expired or offboarded: terminal
ERR_TENANT_READ_ONLY = "TenantReadOnly"  # cancelled, in the read-only grace: generation is a write
ERR_PROFILE_UNAVAILABLE = "ProfileUnavailable"  # Tender outage: retry, never a default profile
ERR_PROFILE_NOT_FOUND = "ProfileVersionNotFound"  # a pinned version is gone: terminal, alert

NON_RETRYABLE = (
    ERR_SCOPE_REVOKED,
    ERR_RESIDENCY,
    ERR_SCHEMA,
    ERR_NOTHING_TO_MINT,
    ERR_IAM_REFUSED,
    ERR_TENANT_SUSPENDED,  # not retried by the activity policy: the workflow's own bounded wait
    ERR_TENANT_INACTIVE,
    ERR_TENANT_READ_ONLY,
    ERR_PROFILE_NOT_FOUND,
)

FIXED_MESSAGES: dict[str, str] = {
    ERR_SCOPE_REVOKED: "scope revoked",
    ERR_RESIDENCY: "residency refused",
    ERR_SCHEMA: "schema violation",
    ERR_NOTHING_TO_MINT: "nothing to mint",
    ERR_INFERENCE: "inference unavailable",
    ERR_STORE: "store unwritable",
    ERR_INTERNAL: "internal error",
    ERR_IAM_UNAVAILABLE: "iam unavailable",
    ERR_IAM_REFUSED: "iam refused",
    ERR_TENANT_SUSPENDED: "tenant access suspended",
    ERR_TENANT_INACTIVE: "tenant inactive",
    ERR_TENANT_READ_ONLY: "tenant read only",
    ERR_PROFILE_UNAVAILABLE: "profile unavailable",
    ERR_PROFILE_NOT_FOUND: "profile version not found",
}

# error type -> the run failure reason fail_run writes (§4.4)
REASON_FOR_ERROR: dict[str, str] = {
    ERR_SCOPE_REVOKED: "scope_revoked",
    ERR_RESIDENCY: "residency_capacity",
    ERR_SCHEMA: "schema_violation",
    ERR_NOTHING_TO_MINT: "internal",
    ERR_INFERENCE: "inference_unavailable",
    ERR_STORE: "artefact_store_unwritable",
    ERR_INTERNAL: "internal",
    # No run failure reason names these, and the enum is the API's. Until it grows one (a decision
    # for the API owner, LLD §4.4): a suspended tenant keeps its own reason, an inactive or
    # read-only tenant can no longer be served (``scope_revoked``), the rest are ``internal``.
    ERR_TENANT_SUSPENDED: "tenant_suspended",
    ERR_TENANT_INACTIVE: "scope_revoked",
    ERR_TENANT_READ_ONLY: "scope_revoked",
    ERR_IAM_UNAVAILABLE: "internal",
    ERR_IAM_REFUSED: "internal",
    ERR_PROFILE_UNAVAILABLE: "internal",
    ERR_PROFILE_NOT_FOUND: "internal",
}


def reason_for(error_type: str) -> str:
    """The failure reason for an error type; anything unknown is ``internal``."""
    return REASON_FOR_ERROR.get(error_type, "internal")
