import asyncio
import json
import structlog

from agno.agent import Agent
from agno.models.google import Gemini

from app.core.config import settings
from app.prompts.email_agent import EMAIL_AGENT_SYSTEM_PROMPT, EMAIL_AGENT_USER_TEMPLATE
from app.schemas.agent import IntentType, ParsedIntent, TokenUsage

logger = structlog.get_logger()


def _build_agent() -> Agent:
    return Agent(
        model=Gemini(id=settings.GEMINI_MODEL),
        instructions=[EMAIL_AGENT_SYSTEM_PROMPT],
        markdown=False,
    )


_agent: Agent | None = None


def get_email_agent() -> Agent:
    global _agent
    if _agent is None:
        _agent = _build_agent()
    return _agent


def _extract_token_usage(response) -> TokenUsage:
    try:
        metrics = getattr(response, "metrics", {}) or {}
        input_tokens = sum(metrics.get("input_tokens", [0]))
        output_tokens = sum(metrics.get("output_tokens", [0]))
        total = input_tokens + output_tokens
        cost = (
            input_tokens * settings.GEMINI_COST_PER_INPUT_TOKEN
            + output_tokens * settings.GEMINI_COST_PER_OUTPUT_TOKEN
        )
        return TokenUsage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total,
            cost_usd=cost,
        )
    except Exception:
        return TokenUsage()


def _parse_json(content: str) -> dict:
    content = content.strip()
    if content.startswith("```"):
        lines = content.split("\n")
        content = "\n".join(lines[1:-1] if lines[-1] == "```" else lines[1:])
    return json.loads(content.strip())


def _safe_build(data: dict, subject: str) -> ParsedIntent:
    """Build ParsedIntent from raw Gemini dict with safe fallbacks for every field."""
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
        is_actionable=bool(data.get("is_actionable", False)),
        summary=data.get("summary") or subject[:100],
    )


def _fallback(subject: str) -> ParsedIntent:
    return ParsedIntent(
        intent_type=IntentType.UNKNOWN,
        confidence=0.0,
        entities={},
        routing_suggestion="coordinator",
        requires_approval=False,
        is_actionable=False,
        summary=f"Could not parse email: {subject[:100]}",
    )


async def parse_email_intent(
    sender: str,
    subject: str,
    body: str,
) -> tuple[ParsedIntent | None, TokenUsage]:
    prompt = EMAIL_AGENT_USER_TEMPLATE.format(
        sender=sender,
        subject=subject,
        body=body[:3000],  # cap body to avoid huge prompts
    )

    try:
        agent = get_email_agent()
        response = await asyncio.to_thread(agent.run, prompt)

        content = getattr(response, "content", "") or ""
        if not content:
            raise ValueError("Empty response from Gemini")

        data = _parse_json(content)
        parsed = _safe_build(data, subject)
        usage = _extract_token_usage(response)

        logger.info(
            "email_intent_parsed",
            intent_type=parsed.intent_type,
            confidence=parsed.confidence,
            sender=sender,
            tokens=usage.total_tokens,
            cost_usd=round(usage.cost_usd, 8),
        )

        return parsed, usage

    except json.JSONDecodeError as e:
        logger.error("email_intent_json_error", error=str(e))
        return _fallback(subject), TokenUsage()
    except Exception as e:
        logger.error("email_intent_error", error=str(e))
        # Return None to signal a hard error — caller should NOT mark as read
        return None, TokenUsage()
