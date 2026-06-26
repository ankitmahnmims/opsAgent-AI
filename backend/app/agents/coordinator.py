import asyncio
import json
import structlog

from agno.agent import Agent
from agno.models.google import Gemini

from app.core.config import settings
from app.prompts.coordinator import COORDINATOR_SYSTEM_PROMPT, COORDINATOR_USER_TEMPLATE
from app.schemas.agent import IntentType, ParsedIntent, TokenUsage

logger = structlog.get_logger()


def _build_agent() -> Agent:
    return Agent(
        model=Gemini(id=settings.GEMINI_MODEL),
        instructions=[COORDINATOR_SYSTEM_PROMPT],
        markdown=False,
    )


_agent: Agent | None = None


def get_coordinator_agent() -> Agent:
    global _agent
    if _agent is None:
        _agent = _build_agent()
    return _agent


def _calculate_cost(input_tokens: int, output_tokens: int) -> float:
    return (
        input_tokens * settings.GEMINI_COST_PER_INPUT_TOKEN
        + output_tokens * settings.GEMINI_COST_PER_OUTPUT_TOKEN
    )


def _extract_token_usage(response) -> TokenUsage:
    try:
        metrics = getattr(response, "metrics", {}) or {}
        input_tokens = sum(metrics.get("input_tokens", [0]))
        output_tokens = sum(metrics.get("output_tokens", [0]))
        total_tokens = input_tokens + output_tokens
        return TokenUsage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            cost_usd=_calculate_cost(input_tokens, output_tokens),
        )
    except Exception:
        return TokenUsage()


def _parse_response_content(content: str) -> dict:
    content = content.strip()
    # Strip markdown code fences if Gemini wraps the response
    if content.startswith("```"):
        lines = content.split("\n")
        content = "\n".join(lines[1:-1] if lines[-1] == "```" else lines[1:])
    return json.loads(content.strip())


def _safe_build(data: dict, context: str) -> ParsedIntent:
    """Build ParsedIntent from raw Gemini dict — tolerates any malformed field."""
    try:
        intent_type = IntentType(data.get("intent_type", "unknown"))
    except ValueError:
        intent_type = IntentType.UNKNOWN

    try:
        confidence = max(0.0, min(1.0, float(data.get("confidence") or 0.0)))
    except (TypeError, ValueError):
        confidence = 0.0

    return ParsedIntent(
        intent_type=intent_type,
        confidence=confidence,
        entities=data.get("entities") or {},
        routing_suggestion=data.get("routing_suggestion") or "coordinator",
        requires_approval=bool(data.get("requires_approval", False)),
        is_actionable=bool(data.get("is_actionable", True)),
        summary=data.get("summary") or context[:120],
    )


def _fallback_intent(message: str) -> ParsedIntent:
    return ParsedIntent(
        intent_type=IntentType.UNKNOWN,
        confidence=0.0,
        entities={},
        routing_suggestion="coordinator",
        requires_approval=False,
        is_actionable=False,
        summary=f"Could not parse intent: {message[:120]}",
    )


async def parse_intent(
    message: str,
    source: str = "api",
    requester_email: str = "unknown",
) -> tuple[ParsedIntent, TokenUsage]:
    prompt = COORDINATOR_USER_TEMPLATE.format(
        message=message,
        source=source,
        requester_email=requester_email or "unknown",
    )

    try:
        agent = get_coordinator_agent()
        response = await asyncio.to_thread(agent.run, prompt)

        content = getattr(response, "content", "") or ""
        if not content:
            raise ValueError("Empty response from Gemini")

        data = _parse_response_content(content)
        parsed = _safe_build(data, message)
        usage = _extract_token_usage(response)

        logger.info(
            "intent_parsed",
            intent_type=parsed.intent_type,
            confidence=parsed.confidence,
            requires_approval=parsed.requires_approval,
            tokens=usage.total_tokens,
            cost_usd=round(usage.cost_usd, 8),
        )

        return parsed, usage

    except json.JSONDecodeError as e:
        logger.error("intent_parse_json_error", error=str(e))
        return _fallback_intent(message), TokenUsage()
    except Exception as e:
        logger.error("intent_parse_error", error=str(e))
        return _fallback_intent(message), TokenUsage()
