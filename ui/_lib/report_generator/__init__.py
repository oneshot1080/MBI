"""Report generator package for MBI Admin Console."""

from ui._lib.report_generator.ai_adapters import (
    BaseAiDraftingAdapter,
    BaseDraftingAdapter,
    ReportDraftingPort,
)
from ui._lib.report_generator.contracts import (
    CveItem,
    ExtractedImage,
    MalwareReportData,
    ReportType,
    ScrapedArticle,
    Severity,
    VulnerabilityReportData,
)
from ui._lib.report_generator.mongodb_patch import (
    MongoDbCveRecord,
    MongoDbPatchError,
    MongoDbPatchReportData,
)
from ui._lib.report_generator.mongodb_patch_docx import render_mongodb_patch_report
from ui._lib.report_generator.patch_tuesday import (
    CveEvidence,
    PatchTuesdayError,
    PatchTuesdayReportData,
)
from ui._lib.report_generator.patch_tuesday_docx import render_patch_tuesday_report

__all__ = [
    "BaseAiDraftingAdapter",
    "CveEvidence",
    "PatchTuesdayError",
    "PatchTuesdayReportData",
    "render_patch_tuesday_report",
    "BaseDraftingAdapter",
    "CveItem",
    "MongoDbCveRecord",
    "MongoDbPatchError",
    "MongoDbPatchReportData",
    "render_mongodb_patch_report",
    "ExtractedImage",
    "MalwareReportData",
    "ReportDraftingPort",
    "ReportType",
    "ScrapedArticle",
    "Severity",
    "VulnerabilityReportData",
]
