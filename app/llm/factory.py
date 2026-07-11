"""LLM + embeddings provider abstraction, driven by config.yaml.

Every place in the codebase that needs an LLM or embedder should call
get_llm() / get_embedder() / get_eval_llm() from here rather than
instantiating ChatOpenAI(...) directly — this keeps provider/model choice
centralized and swappable (mirrors the educosys_claude reference pattern).

config.yaml blocks used:
    llm:      { provider, model, temperature }   → orchestrator reasoning
    embedder: { provider, model }                → RAG embeddings (1536 dims)
    evals:    { provider, model, temperature }    → C5 eval judge
"""
from langchain_openai import ChatOpenAI, OpenAIEmbeddings

from app.config import config
from app.observability.logger import get_logger

logger = get_logger(__name__)


def get_llm() -> ChatOpenAI:
    """Return the orchestrator LLM based on config.yaml's `llm` block."""
    cfg = config["llm"]
    provider = cfg["provider"]
    model = cfg["model"]
    temperature = cfg.get("temperature", 0)
    logger.info(f"Using LLM provider: {provider}, model: {model}")

    if provider.upper() == "OPENAI":
        return ChatOpenAI(model=model, temperature=temperature)

    raise ValueError(f"Unsupported LLM provider: {provider}")


def get_embedder() -> OpenAIEmbeddings:
    """Return the embeddings model based on config.yaml's `embedder` block.

    Used by app/context/indexers/* and app/context/retrievers/* — never
    instantiate OpenAIEmbeddings directly in those modules.
    """
    cfg = config["embedder"]
    provider = cfg["provider"]
    model = cfg["model"]
    logger.info(f"Using embeddings provider: {provider}, model: {model}")

    if provider.upper() == "OPENAI":
        return OpenAIEmbeddings(model=model)

    raise ValueError(f"Unsupported embeddings provider: {provider}")


def get_eval_llm() -> ChatOpenAI:
    """Return the LLM used by the C5 eval judge (app/evals/evaluator.py)."""
    cfg = config["evals"]
    provider = cfg["provider"]
    model = cfg["model"]
    temperature = cfg.get("temperature", 0)
    logger.info(f"Using eval LLM provider: {provider}, model: {model}")

    if provider.upper() == "OPENAI":
        return ChatOpenAI(model=model, temperature=temperature)

    raise ValueError(f"Unsupported eval LLM provider: {provider}")


def get_reasoning_llm() -> ChatOpenAI:
    """Return the reasoning-tier LLM for tasks that benefit from deeper
    deliberation than the main conversational loop — currently used by
    app/skills/design.py's design_application.

    Falls back to get_llm() (the main model) if config.yaml's
    `reasoning_llm.model` is left blank, so nothing breaks before a
    reasoning model has been chosen.
    """
    cfg = config.get("reasoning_llm", {})
    model = (cfg.get("model") or "").strip()
    if not model:
        logger.info("reasoning_llm.model not set in config.yaml — falling back to the main llm")
        return get_llm()

    provider = cfg.get("provider", "OPENAI")
    reasoning_effort = cfg.get("reasoning_effort")
    logger.info(f"Using reasoning LLM provider: {provider}, model: {model}, reasoning_effort: {reasoning_effort}")

    if provider.upper() == "OPENAI":
        kwargs = {"model": model}
        # NOTE: exact parameter name/support for reasoning effort varies by
        # langchain-openai version and model family — verify against your
        # installed version before relying on this. Passed via
        # model_kwargs so it's forwarded straight to the API without
        # langchain needing to know about it explicitly.
        if reasoning_effort:
            kwargs["model_kwargs"] = {"reasoning_effort": reasoning_effort}
        return ChatOpenAI(**kwargs)

    raise ValueError(f"Unsupported LLM provider: {provider}")
