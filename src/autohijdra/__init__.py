"""AutoHijdra application package.

Core modules avoid importing optional desktop dependencies.
"""

from autohijdra.domain import GradeStatus, HijdraScore, Region, RegionGrade
from autohijdra.review import ReviewSession
from autohijdra.volume import Volume

__all__ = [
    "GradeStatus",
    "HijdraScore",
    "Region",
    "RegionGrade",
    "ReviewSession",
    "Volume",
]
__version__ = "0.2.0"
