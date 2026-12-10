import os
from langchain_google_genai import ChatGoogleGenerativeAI


def get_llm(temperature: float = 0.3) -> ChatGoogleGenerativeAI:
    """Return a configured Gemini chat model for LangChain LCEL chains."""
    model = (os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite") or "").strip().strip('"').strip("'") or "gemini-3.5-flash-lite"
    api_key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip().strip('"').strip("'") or None
    if not api_key:
        raise RuntimeError(
            "GEMINI_API_KEY (or GOOGLE_API_KEY) is not set in environment / .env"
        )
    kwargs = {"model": model, "google_api_key": api_key}
    # Gemini 3.x+ models use fixed sampling defaults and warn if temperature is passed.
    if not model.startswith(("gemini-3", "gemini-4")):
        kwargs["temperature"] = temperature
    return ChatGoogleGenerativeAI(**kwargs)
