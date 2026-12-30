"""pydantic-ai counts the tokens of reasoning models, which Sanad's budget needs."""

from pydantic_ai.usage import RequestUsage

# A real OpenRouter usage block (DeepSeek), as the OpenAI client dumps it.
OPENROUTER_USAGE = {
    "completion_tokens": 33,
    "prompt_tokens": 32,
    "total_tokens": 65,
    "completion_tokens_details": {
        "audio_tokens": 0,
        "reasoning_tokens": 30,
        "image_tokens": 0,
    },
    "prompt_tokens_details": {
        "audio_tokens": 0,
        "cached_tokens": 0,
        "cache_write_tokens": 0,
        "video_tokens": 0,
    },
    "cost": 1.704e-05,
    "is_byok": False,
    "cost_details": {"upstream_inference_cost": 1.704e-05},
}


def extract():
    return RequestUsage.extract(
        {"model": "deepseek/deepseek-v4.1-flash", "usage": OPENROUTER_USAGE},
        provider="openrouter",
        provider_url="https://openrouter.ai/api/v1",
        provider_fallback="openai",
        api_flavor="chat",
        details={"reasoning_tokens": 30},
    )


def test_a_reasoning_models_tokens_are_counted():
    usage = extract()

    assert (usage.input_tokens, usage.output_tokens) == (32, 33)
    assert usage.details["reasoning_tokens"] == 30
