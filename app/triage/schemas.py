from pydantic import BaseModel, Field
from typing import Literal

class TriageResult(BaseModel):

    case_id: str

    urgency_tier: Literal[
        "Low",
        "Medium",
        "High",
        "Critical"
    ]

    recommended_next_steps: list[str]

    flags: list[str]

    confidence: float = Field(
        ge=0.0,
        le=1.0
    )

    requires_human_review: bool