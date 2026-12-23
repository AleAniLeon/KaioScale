"""
KaioScale Application Tabs Package.
"""
from .tab_propeller import TabPropeller
from .tab_parameters import TabParameters
from .tab_simulation import TabSimulation
from .tab_results import TabResults
from .tab_comparison import TabComparison
from .tab_export import TabExport

__all__ = [
    "TabPropeller",
    "TabParameters",
    "TabSimulation",
    "TabResults",
    "TabComparison",
    "TabExport",
]
