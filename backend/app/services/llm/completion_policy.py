def completion_mode_options(provider: str) -> dict:
    """Keep the output allowance for the answer on bounded DeepSeek calls."""
    if provider.strip().lower() == "deepseek":
        return {"thinking": {"type": "disabled"}}
    return {}


def require_complete_choice(provider: str, choice: dict, content: str) -> None:
    # Some compatible endpoints omit the reason. DeepSeek provides it and
    # must explicitly report a complete choice before we use its content.
    allowed_reasons = ("stop",) if provider.strip().lower() == "deepseek" else (None, "stop")
    if (choice.get("finish_reason") not in allowed_reasons
            or not isinstance(content, str) or not content.strip()):
        raise ValueError("Model completion was empty or incomplete.")
