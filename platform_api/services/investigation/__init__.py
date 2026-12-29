"""Role C Investigation Studio backend normalization services."""
from platform_api.services.investigation.adapter import build_investigation_view
from platform_api.services.investigation.service import InvestigationService

__all__ = ["InvestigationService", "build_investigation_view"]
