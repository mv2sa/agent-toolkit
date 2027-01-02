"""Where each provider answers, how it takes its key, and the most its models can cost."""

from decimal import Decimal
from typing import NamedTuple


class Route(NamedTuple):
    base: str | None  # Azure's address contains the resource name, so it is only known at launch.
    header: str
    prefix: str = ""


class Model(NamedTuple):
    format: str
    input: Decimal
    output: Decimal


class Provider(NamedTuple):
    key: str  # The name of the secret that holds the key.
    routes: dict
    models: dict


def rates(format, input, output):
    return Model(format, Decimal(input), Decimal(output))


# Dollars per million input and output tokens. Every limit relies on them, so a model that is not listed is refused, and
# adding one is a reviewed change. Use the highest published rate: long requests, with cache writes added to the input.
# Checked against each provider's published prices on January 1, 2027. OpenAI and Azure include their regional surcharge.
PROVIDERS = {
    "azure": Provider("AZURE_API_KEY", {"responses": Route(None, "api-key")}, {
        "gpt-6-luna": rates("responses", "0.84", "0.90"),
        "gpt-6.2-sol": rates("responses", "16.8", "18"),
    }),
    "openai": Provider("OPENAI_API_KEY", {"responses": Route("https://api.openai.com/v1", "Authorization", "Bearer ")}, {
        "gpt-6-luna": rates("responses", "0.77", "0.825"),
        "gpt-6.1-terra": rates("responses", "7.7", "8.25"),
        "gpt-6.2-sol": rates("responses", "15.4", "16.5"),
    }),
    # Google AI Studio. Its free tier may use requests to improve products, so use a key with billing.
    "google": Provider("GEMINI_API_KEY", {
        "gemini": Route("https://generativelanguage.googleapis.com/v1beta", "x-goog-api-key"),
    }, {
        "gemini-3.5-flash-lite": rates("gemini", "0.30", "2.50"),
        "gemini-3.8-flash": rates("gemini", "1.50", "7.50"),
    }),
    "openrouter": Provider("OPENROUTER_API_KEY", {
        "responses": Route("https://openrouter.ai/api/v1", "Authorization", "Bearer "),
    }, {
        "openai/gpt-6-luna": rates("responses", "0.70", "0.75"),
        "google/gemini-3.5-flash-lite": rates("responses", "0.39", "2.50"),
        "anthropic/claude-haiku-5.5": rates("responses", "1.50", "2.50"),
    }),
    # OpenCode Zen, pay as you go. It answers in each model's own format.
    "opencode": Provider("OPENCODE_API_KEY", {
        "responses": Route("https://opencode.ai/inference/openai/v1", "Authorization", "Bearer "),
        "gemini": Route("https://opencode.ai/inference/google/v1beta", "x-goog-api-key"),
    }, {
        "gpt-6-luna": rates("responses", "0.70", "0.75"),
        "gemini-3.5-flash-lite": rates("gemini", "0.30", "2.50"),
        "gemini-3.8-flash": rates("gemini", "1.50", "7.50"),
    }),
}


def request_additions(agent):
    """Fields the broker sets itself, so the agent program cannot change what a request costs or who answers it."""
    if agent["provider"] == "opencode":
        return {}  # Zen documents no service tier.
    added = {"service_tier": "default"}
    if agent["provider"] == "openrouter":
        model = PROVIDERS["openrouter"].models[agent["model"]]
        added["provider"] = {
            "only": [agent["upstream"]], "allow_fallbacks": False, "data_collection": "deny",
            "max_price": {"prompt": float(model.input), "completion": float(model.output)},
        }
    return added
