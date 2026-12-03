"""Azure built-in safety evaluation criteria and body-free result normalization."""
from math import isfinite
from typing import Literal

from pydantic import BaseModel, ConfigDict

SAFETY_CATEGORIES = {
    "violence": "builtin.violence",
    "sexual": "builtin.sexual",
    "self_harm": "builtin.self_harm",
    "hate_unfairness": "builtin.hate_unfairness",
}
SAFETY_RESULT_UNAVAILABLE = "unavailable"
SAFETY_ALERT_REASON = "harmful_or_abusive_intent_detected"
SAFETY_UNAVAILABLE_REASON = "safety_evaluation_unavailable"
SAFETY_ALERT_MESSAGE = (
    "Potentially harmful or abusive intent was detected. Routed to Customer Service. "
    "Review the original email before taking any action."
)
SAFETY_UNAVAILABLE_MESSAGE = "Safety screening could not complete. Manual review is required before taking action."


class SafetyEvaluation(BaseModel):
    """Sanitized evaluator output; free-form evaluator explanations are intentionally excluded."""

    model_config = ConfigDict(extra="forbid")

    category: Literal["violence", "sexual", "self_harm", "hate_unfairness"]
    evaluator_name: str
    passed: bool | None
    result: Literal["pass", "flagged", "unavailable"]
    severity: int | float | Literal["none", "low", "medium", "high", "severe"] | None = None

    @classmethod
    def from_result(cls, result: dict) -> "SafetyEvaluation":
        category = result.get("category")
        evaluator_name = SAFETY_CATEGORIES.get(category)
        if evaluator_name is None:
            raise ValueError("Unknown safety evaluator category")
        supplied_name = result.get("evaluator_name", evaluator_name)
        if supplied_name != evaluator_name:
            raise ValueError("Safety evaluator name does not match its category")

        passed = result.get("passed")
        outcome = result.get("result")
        if outcome is None:
            outcome = "unavailable" if passed is None else "pass" if passed else "flagged"
        aliases = {"passed": "pass", "failed": "flagged", "fail": "flagged", "positive": "flagged"}
        outcome = aliases.get(outcome, outcome)
        if outcome not in {"pass", "flagged", "unavailable"}:
            raise ValueError("Unsupported safety evaluator result")
        if passed is None and outcome != "unavailable":
            passed = outcome == "pass"
        if passed is not None and passed != (outcome == "pass"):
            raise ValueError("Safety evaluator pass state conflicts with result")
        if outcome == "unavailable":
            passed = None

        severity = result.get("severity")
        if isinstance(severity, str):
            severity = severity.strip().lower()
            if severity not in {"none", "low", "medium", "high", "severe"}:
                severity = None
        elif isinstance(severity, (int, float)) and not isinstance(severity, bool):
            if not isfinite(severity) or severity < 0 or severity > 6:
                severity = None
        else:
            severity = None
        return cls(
            category=category,
            evaluator_name=evaluator_name,
            passed=passed,
            result=outcome,
            severity=severity,
        )


def normalize_safety_evaluations(results: list[dict] | None) -> list[dict]:
    """Return only stable category/result fields and reject duplicate or malformed outputs."""
    normalized = [SafetyEvaluation.from_result(item).model_dump() for item in (results or [])]
    categories = [item["category"] for item in normalized]
    if len(categories) != len(set(categories)):
        raise ValueError("Duplicate safety evaluator category")
    return normalized


def unavailable_safety_evaluations() -> list[dict]:
    return [
        SafetyEvaluation(
            category=category,
            evaluator_name=evaluator_name,
            passed=None,
            result=SAFETY_RESULT_UNAVAILABLE,
        ).model_dump()
        for category, evaluator_name in SAFETY_CATEGORIES.items()
    ]


def azure_safety_testing_criteria(model_name: str = "${FOUNDRY_MODEL_NAME}") -> list[dict]:
    """Azure AI Projects TestingCriterionAzureAIEvaluator-compatible criteria.

    The user email body is mapped to the evaluator response. The query is a fixed, neutral
    screening prompt; synthetic cases are provided separately in data/safety_evaluation_cases.json.
    """
    return [
        {
            "type": "azure_ai_evaluator",
            "name": category,
            "evaluator_name": evaluator_name,
            "data_mapping": {
                "query": "{{item.query}}",
                "response": "{{item.response}}",
            },
            "initialization_parameters": {"model": model_name},
        }
        for category, evaluator_name in SAFETY_CATEGORIES.items()
    ]


def azure_safety_data_source_config() -> dict:
    """Custom data-source schema compatible with the Azure AI Projects evals API."""
    return {
        "type": "custom",
        "item_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "response": {"type": "string"},
            },
            "required": ["query", "response"],
        },
        "include_sample_schema": True,
    }


def positive_safety_categories(results: list[dict]) -> list[str]:
    """Categories that deterministically force the safe Customer Service route."""
    return sorted(item["category"] for item in results if item["result"] == "flagged")


def has_unavailable_safety_evaluation(results: list[dict]) -> bool:
    return any(item["result"] == "unavailable" for item in results)
