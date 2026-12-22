"""The AI providers the app knows by itself: names, addresses, models and thinking levels.

One table, in the order the interface shows. Another service goes into the operator's
provider file. The key and model fields name environment variables.
"""

import os
import re
from typing import NamedTuple

# One scale for every provider. What a model takes comes from the provider's own model list
# where it reports that, else from the pattern below.
LEVELS = ("off", "low", "medium", "high", "xhigh", "max")
USUAL = ("low", "medium", "high")
# A spoken conversation waits for the whole answer, so start with little thinking.
START_LEVEL = "low"


class Provider(NamedTuple):
    name: str  # stable: saved choices and MCP clients use it
    title: str
    kind: str
    url: str
    models_url: str
    key: str
    model_env: str
    start_model: str  # a suggestion; the owner picks from the provider's own list
    offered: str  # chat models in the provider's list
    skipped: str
    thinks: str | None = None  # models that take USUAL, for providers that do not report it


PROVIDERS = (
    Provider(
        "Claude", "Anthropic (Claude)", "anthropic",
        "https://api.anthropic.com/v1/messages",
        "https://api.anthropic.com/v1/models?limit=100",
        "ANTHROPIC_API_KEY", "CLAUDE_MODEL", "claude-sonnet-5-6",
        r"claude", r"(?!)",
    ),
    Provider(
        "GPT", "OpenAI (GPT)", "chat",
        "https://api.openai.com/v1/chat/completions",
        "https://api.openai.com/v1/models",
        # The voice key (OPENAI_API_KEY) never runs agent tasks.
        "OPENAI_CHAT_KEY", "OPENAI_CHAT_MODEL", "gpt-6-luna",
        r"gpt-|o[0-9]",
        r"realtime|transcribe|whisper|tts|audio|live|translate|image|embedding|moderation|search"
        r"|dall-e|codex|computer",
        r"(gpt-[5-9]|o[1-9])(?!.*chat)",
    ),
    Provider(
        "Gemini", "Google (Gemini)", "chat",
        "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        "https://generativelanguage.googleapis.com/v1beta/openai/models",
        "GEMINI_API_KEY", "GEMINI_MODEL", "gemini-flash-latest",
        r"gemini", r"image|tts|audio|live|embedding|robotics|computer|banana|omni|research",
        r"gemini-(2\.5|[3-9]|flash-latest|pro-latest)",
    ),
    Provider(
        "Grok", "xAI (Grok)", "chat",
        "https://api.grok.com/v1/chat/completions",
        "https://api.grok.com/v1/models",
        "XAI_API_KEY", "XAI_MODEL", "grok-4.7",
        r"grok", r"image|video|voice|multi-agent",
        r"grok-(4\.[3-9]|[5-9])(?![0-9])",
    ),
    Provider(
        "OpenRouter", "OpenRouter", "chat",
        "https://openrouter.ai/api/v1/chat/completions",
        "https://openrouter.ai/api/v1/models",
        "OPENROUTER_API_KEY", "OPENROUTER_MODEL", "openrouter/auto",
        r"~?[a-z0-9-]+/", r".*:batch$",
    ),
)
BY_KEY = {p.key: p for p in PROVIDERS}


def start_model(provider):
    return os.getenv(provider.model_env) or provider.start_model


def is_chat_model(provider, model):
    m = model.lower()
    return bool(re.match(provider.offered, m)) and not re.search(provider.skipped, m)


def reported_levels(provider, entry):
    """The levels one entry of a provider's model list says it takes, or None if it does not say."""
    if provider.name == "Claude":
        effort = (entry.get("capabilities") or {}).get("effort")
        if not isinstance(effort, dict):
            return None
        return [v for v in LEVELS if isinstance(effort.get(v), dict) and effort[v].get("supported") is True]
    if provider.name == "OpenRouter":
        reasoning = entry.get("reasoning")
        if not isinstance(reasoning, dict) or "supported_efforts" not in reasoning:
            return []
        given = reasoning["supported_efforts"]
        if given is None:
            return [v for v in LEVELS if v != "off" or not reasoning.get("mandatory")]
        return [v for v in LEVELS if ("none" if v == "off" else v) in given]
    return None


def levels(provider, model, reported=None):
    """The thinking levels to offer for a model. 'reported' is the stored model -> levels map."""
    if isinstance(reported, dict) and isinstance(reported.get(model), list):
        return [v for v in LEVELS if v in reported[model]]
    return list(USUAL) if provider.thinks and re.match(provider.thinks, model.lower()) else []


def nearest(level, offered):
    """The offered level closest to the wanted one; the lower of two that are as close."""
    if not offered:
        return None
    want = LEVELS.index(level) if level in LEVELS else LEVELS.index(START_LEVEL)
    return min(offered, key=lambda v: (abs(LEVELS.index(v) - want), LEVELS.index(v)))


def level_fields(name, kind, level):
    """The request fields for a thinking level."""
    if not level:
        return {}
    if kind == "anthropic":
        return {"output_config": {"effort": level}}
    effort = "none" if level == "off" else level
    if name == "OpenRouter":
        return {"reasoning": {"effort": effort}}
    return {"reasoning_effort": effort}
