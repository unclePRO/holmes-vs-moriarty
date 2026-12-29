"""The one object every route uses."""
from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from platform_api.core.catalog import Catalog
from platform_api.core.config import Settings
from platform_api.core.jobs import Jobs
from platform_api.core.store import CaseStore


class Platform:
    def __init__(self, settings: Settings) -> None:
        self.settings, self.catalog = settings, Catalog(settings)
        self.store = CaseStore(settings.data, self.catalog)
        self.jobs = Jobs(settings, self.store)
        self.features: list[str] = []
        self.shop = None  # The healthy shop for attacks. Made by routers/attack.py on first use.


def _platform(request: Request) -> Platform:
    return request.app.state.platform


PlatformDep = Annotated[Platform, Depends(_platform)]
