"""The unit of specialist work: a task is a set of evidence items assigned to one profile by the Analysis Lead."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any


from tracex.seam import (  # noqa: F401 - re-exported: the names moved to the seam
    evidence_ref,
    EvidenceItem,
    AgentTask,
)




