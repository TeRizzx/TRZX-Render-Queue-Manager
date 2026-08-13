"""
diagnostics/models.py
------------------------
Plain data structures for the Queue Diagnostics system. No Qt
dependency here on purpose - these are shared between the checking
engine (which runs partly via QProcess) and the results UI.
"""

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional


class DiagStatus(Enum):
    PASS = "pass"
    WARN = "warn"
    FAIL = "fail"

    @property
    def icon(self) -> str:
        return {"pass": "\u2714", "warn": "\u26A0", "fail": "\u2716"}[self.value]

    @property
    def label(self) -> str:
        return {"pass": "Passed", "warn": "Warning", "fail": "Critical Error"}[self.value]


# Severity ranking so "worst status wins" when rolling items up into an
# overall per-job / per-queue status.
_SEVERITY = {DiagStatus.PASS: 0, DiagStatus.WARN: 1, DiagStatus.FAIL: 2}


def worst_of(*statuses: DiagStatus) -> DiagStatus:
    result = DiagStatus.PASS
    for s in statuses:
        if s is not None and _SEVERITY[s] > _SEVERITY[result]:
            result = s
    return result


@dataclass
class DiagnosticItem:
    category: str          # e.g. "Blender", "Blend File", "Output", "Assets", "Rendering", "Hardware", "Queue"
    name: str               # short check name, e.g. "Blender Version Supported"
    status: DiagStatus
    description: str        # human-readable detail of what was found
    fix: str = ""            # suggested fix, empty for clean passes

    def to_dict(self) -> dict:
        return {
            "category": self.category,
            "name": self.name,
            "status": self.status.value,
            "description": self.description,
            "fix": self.fix,
        }

    @staticmethod
    def from_dict(d: dict) -> "DiagnosticItem":
        try:
            status = DiagStatus(d.get("status", "pass"))
        except ValueError:
            status = DiagStatus.PASS
        return DiagnosticItem(
            category=d.get("category", ""),
            name=d.get("name", ""),
            status=status,
            description=d.get("description", ""),
            fix=d.get("fix", ""),
        )


@dataclass
class JobDiagnosticReport:
    job_id: str
    file_name: str
    items: List[DiagnosticItem] = field(default_factory=list)
    checked_at: float = field(default_factory=time.time)

    @property
    def overall_status(self) -> DiagStatus:
        return worst_of(*(i.status for i in self.items)) if self.items else DiagStatus.PASS

    def counts(self):
        passed = sum(1 for i in self.items if i.status == DiagStatus.PASS)
        warnings = sum(1 for i in self.items if i.status == DiagStatus.WARN)
        errors = sum(1 for i in self.items if i.status == DiagStatus.FAIL)
        return passed, warnings, errors

    def to_dict(self) -> dict:
        return {
            "job_id": self.job_id,
            "file_name": self.file_name,
            "items": [i.to_dict() for i in self.items],
            "checked_at": self.checked_at,
        }

    @staticmethod
    def from_dict(d: dict) -> "JobDiagnosticReport":
        return JobDiagnosticReport(
            job_id=d.get("job_id", ""),
            file_name=d.get("file_name", ""),
            items=[DiagnosticItem.from_dict(i) for i in d.get("items", [])],
            checked_at=d.get("checked_at", time.time()),
        )


@dataclass
class QueueDiagnosticsSummary:
    reports: List[JobDiagnosticReport] = field(default_factory=list)
    cancelled: bool = False

    @property
    def jobs_checked(self) -> int:
        return len(self.reports)

    @property
    def total_passed(self) -> int:
        return sum(r.counts()[0] for r in self.reports)

    @property
    def total_warnings(self) -> int:
        return sum(r.counts()[1] for r in self.reports)

    @property
    def total_errors(self) -> int:
        return sum(r.counts()[2] for r in self.reports)

    @property
    def has_critical_errors(self) -> bool:
        return self.total_errors > 0

    @property
    def ready_to_render(self) -> bool:
        return self.jobs_checked > 0 and not self.has_critical_errors and not self.cancelled

    def report_for(self, job_id: str) -> Optional[JobDiagnosticReport]:
        return next((r for r in self.reports if r.job_id == job_id), None)

    def to_dict(self) -> dict:
        return {
            "reports": [r.to_dict() for r in self.reports],
            "cancelled": self.cancelled,
        }

    @staticmethod
    def from_dict(d: dict) -> "QueueDiagnosticsSummary":
        return QueueDiagnosticsSummary(
            reports=[JobDiagnosticReport.from_dict(r) for r in d.get("reports", [])],
            cancelled=d.get("cancelled", False),
        )
