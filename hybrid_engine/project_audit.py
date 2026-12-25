"""Read-only entry point combining bounded assessment and implementation advice.

The result is a baseline for an authorized AI reviewer, not a full security audit.
No target code, tests, database queries, or network operations are executed.
"""
from __future__ import annotations

from pathlib import Path

from .assessment import MAX_BYTES, MAX_FILES, assess_project
from .advisor import advise
from .db_guard import MAX_FILES as DB_MAX_FILES
from .health import compute_health
from .workspace_audit import audit_workspace, single_pass_coverage


def project_audit(target: Path, *, auto_scope: bool = True,
                  include_manifest: bool = False) -> dict:
    """Preserve v0.11 baseline, with optional batches and explicit coverage."""
    assessment = assess_project(target)
    advice = advise(assessment)
    coverage = assessment["coverage"]
    needs_batches = bool(
        auto_scope and coverage["truncated"]
        and (coverage["candidate_files"] >= MAX_FILES
             or coverage["db_files_scanned"] >= DB_MAX_FILES)
    )
    workspace = audit_workspace(target, include_manifest=include_manifest) if needs_batches else None
    if workspace is not None:
        wc = workspace["coverage"]
        summary = {
            "schema_version": 1,
            "scope": "automatic_workspace",
            "enumerated_regular_files": wc["enumerated_regular_files"],
            "enumeration_complete": (
                not wc["enumeration"]["truncated"]
                and wc["enumeration"]["errors"] == 0),
            "eligible_files": wc["eligible_files"],
            "assigned_files": wc["assigned_files"],
            "unassigned_files": wc["unassigned_files"],
            "unreadable_or_oversized_files": wc["unreadable_or_oversized_files"],
            "left_out_examples": wc["left_out_examples"],
            "file_byte_limit": MAX_BYTES,
            "private_env_files_excluded": wc["private_env_files_excluded"],
            "general_files_scanned": sum(p["general_files_scanned"]
                                         for p in workspace["partitions"]),
            "db_files_scanned": sum(p["db_files_scanned"]
                                    for p in workspace["partitions"]),
            "first_pass_candidate_files": coverage["candidate_files"],
            "first_pass_status": coverage["status"],
            "effective_status": wc["status"],
            "note": ("Assigned files are allocated to bounded static scans, not "
                     "proof of runtime coverage or successful review of every concern."),
        }
        manifest = workspace.pop("file_manifest", None)
    else:
        summary, manifest = single_pass_coverage(
            target, assessment, include_manifest=include_manifest)
    has_database = bool(
        assessment.get("database_signals")
        or any(item.get("source") == "db_guard" for item in assessment.get("findings", []))
        or (workspace is not None and
            (workspace["database_signals"] or any(
                item["source"] == "db_guard" for item in workspace["findings"])))
    )

    # This matrix describes *tool capabilities*, not a claim that every topic
    # has been thoroughly reviewed. The connected agent performs further review.
    matrix = {
        "architecture": "PARTIAL_STATIC",
        "code_dependencies": "PARTIAL_STATIC",
        "database": "PARTIAL_STATIC" if has_database else "NOT_DETECTED",
        "security_privacy": "PARTIAL_STATIC",
        "tests_reliability": "NOT_RUN",
        # Static opportunities only (asset weight, eager routes, query shape); nothing is timed.
        "performance_operations": "PARTIAL_STATIC",
        "documentation_continuity": "NOT_VERIFIED",
    }
    report = {
        "schema_version": 1,
        "kind": "hybrid.project-audit.v1",
        "mode": "static_read_only",
        "target": assessment["target"],
        "status": assessment["status"],
        "coverage": assessment["coverage"],
        "coverage_summary": summary,
        "dimensions": matrix,
        "assessment": assessment,
        "advisor": advice,
        "tests": {"status": "NOT_RUN", "reason": "Project scripts are never executed."},
        "changes": {"status": "NOT_APPLIED", "target_files_modified": 0},
        "limitations": [
            "Read-only baseline only; use docs/PROJECT_AUDIT.md for a multi-dimensional human/agent review.",
            "Static scan may be incomplete or truncated; inspect coverage before conclusions.",
            "PARTIAL_STATIC does not imply full verification or a security certification.",
            "No live RLS/GRANT tests, production access, runtime tests, model calls, or PR creation.",
            "Review and authorize each proposed change separately.",
            "Root assessment and its Advisor keep their original status; consult workspace separately when batches were executed.",
        ],
    }
    if workspace is not None:
        report["workspace"] = workspace
    if manifest is not None:
        report["file_manifest"] = manifest
    if "architecture_map" in assessment:
        report["architecture_map"] = assessment["architecture_map"]
    report["health"] = compute_health(report)
    return report
