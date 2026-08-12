"""LogisticsOfficeAutomation Python v3 package."""

from .models import AutomationConfig
from .service import process_attendance

__all__ = ["AutomationConfig", "process_attendance"]
__version__ = "3.0.0a1"
