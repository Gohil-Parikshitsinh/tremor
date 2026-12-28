"""Pydantic schemas every structured LLM node validates its JSON output against.

Each node (`agents.graph`) asks the model for JSON matching one of these,
parses it with `model_validate_json`, retries once on a `ValidationError` with
the error appended to the prompt, and otherwise fails that node cleanly (see
docs/AGENTS.md "Guardrails"). None of these feed directly into the final risk
score — `agents.scoring.score_story` only ever reads specific, named fields
(classification, has_call_to_action, each evidence verdict), never a raw
number the model made up.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

TriageClassification = Literal[
    "factual_claim", "call_to_action", "event_report", "opinion", "other"
]
FactCheckVerdict = Literal["supports", "contradicts", "unclear"]


class StructuredLLMModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TriageResult(StructuredLLMModel):
    classification: TriageClassification
    claim_en: str = Field(description="The main claim, as one neutral English sentence.")
    claim_original: str = Field(description="The claim in its original language/wording.")
    claim_language: str = Field(description="BCP-47-ish tag, e.g. en, hi, gu, hinglish.")
    has_call_to_action: bool = Field(
        description="Whether the content urges people to do something (share, avoid, gather)."
    )
    reason: str = Field(description="One short, plain-language reason for the classification.")


class QueryPlan(StructuredLLMModel):
    queries: list[str] = Field(default_factory=list, max_length=3)


class FactCheckVerdictItem(StructuredLLMModel):
    verdict: FactCheckVerdict
    quote: str = Field(
        default="",
        description=(
            "The exact sentence, copied verbatim from exactly one evidence item's own "
            "snippet, that justifies the verdict. This quote is how the verdict is matched "
            "back to the evidence item it's about — never paraphrase, translate or invent "
            "it. Empty only for 'unclear'."
        ),
    )


class FactCheckResult(StructuredLLMModel):
    verdicts: list[FactCheckVerdictItem] = Field(default_factory=list)
