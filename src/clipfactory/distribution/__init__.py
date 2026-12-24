"""Post text, approval, hand-over to a person and, only behind every gate, uploads. See docs/PUBLISHING.md."""
from ..core.models import Attribution, Publication
from .gate import Blocker, Passed, Verdict, check
from .package import Draft, PackageError, build_package, check_text, draft_package, post_text
from .publications import package_hash
from .publish import DryRun, ManualExport, Outcome, Publisher, YouTubePublisher, publish, record_post, settle
from .review import (
    Answer,
    Decided,
    Reason,
    ReviewError,
    Trim,
    Waiting,
    approve_text,
    decide,
    decide_many,
    queue,
    summary,
)
from .settings import DistributionSettings, PlatformSpec, platform, settings
from .youtube import YouTube

__all__ = [
    "Answer", "Attribution", "Blocker", "Decided", "DistributionSettings", "Draft", "DryRun", "ManualExport", "Outcome", "PackageError", "Passed", "PlatformSpec",
    "Publication", "Publisher", "Reason", "ReviewError", "Trim", "Verdict", "Waiting", "YouTube", "YouTubePublisher", "approve_text", "build_package", "check",
    "check_text", "decide", "decide_many", "draft_package", "package_hash", "platform", "post_text", "publish", "queue", "record_post", "settings", "settle", "summary",
]
