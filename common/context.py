"""Object passed through stages so each module stays independently testable."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from common.config import Settings
from common.http import HttpClient, HttpClientProtocol
from common.state import StateStore


@dataclass
class StageContext:
    settings: Settings
    state: StateStore
    dry_run: bool = False
    http: HttpClientProtocol = field(default_factory=HttpClient)
    data: dict[str, Any] = field(default_factory=dict)
