"""Unified LangChain structured-output runtime, LCEL chains, and research tools for YT_AGENT."""

from __future__ import annotations

import atexit
import importlib.metadata
import json
import os
from typing import Any, TypeVar

from langchain_core.prompt_values import PromptValue
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable, RunnableConfig, RunnableLambda
from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel

ModelT = TypeVar("ModelT", bound=BaseModel)

SUPPORTED_SELECTORS = ("ollama", "gemini", "openai", "copilot", "antigravity")


def use_native_langchain_ollama() -> bool:
    """Opt-in switch to run Ollama calls directly via langchain_ollama.ChatOllama."""
    return os.getenv("YT_AGENT_LANGCHAIN_OLLAMA", "false").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def build_ollama_chat_model(
    *,
    model: str | None = None,
    base_url: str | None = None,
    temperature: float = 0.2,
    num_ctx: int = 4096,
    num_predict: int = 1024,
    reasoning: bool = False,
):
    """Create a configured LangChain ChatOllama instance."""
    from langchain_ollama import ChatOllama
    import shorts_agent

    resolved_model = (model or shorts_agent.OLLAMA_MODEL or "qwen3:4b").strip()
    resolved_url = (
        base_url or os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
    ).strip()
    return ChatOllama(
        model=resolved_model,
        base_url=resolved_url,
        temperature=temperature,
        num_ctx=num_ctx,
        num_predict=num_predict,
        reasoning=reasoning,
        keep_alive="30m",
    )


def build_structured_prompt(system_message: str | None = None) -> ChatPromptTemplate:
    """Construct a ChatPromptTemplate for structured JSON generation."""
    messages: list[tuple[str, str]] = []
    if system_message and system_message.strip():
        messages.append(("system", "{system_message}"))
    messages.append(("human", "{prompt}"))
    return ChatPromptTemplate.from_messages(messages)


def _prompt_value_to_text(prompt_value: PromptValue | str) -> str:
    if isinstance(prompt_value, str):
        return prompt_value
    parts: list[str] = []
    for message in prompt_value.to_messages():
        content = message.content
        if isinstance(content, str) and content.strip():
            parts.append(content)
        elif isinstance(content, list):
            text_chunks = [
                str(item.get("text", ""))
                for item in content
                if isinstance(item, dict) and item.get("text")
            ]
            if text_chunks:
                parts.append("\n".join(text_chunks))
    return "\n\n".join(parts)


def _merge_runnable_config(
    *,
    selector: str,
    schema: type[BaseModel] | None,
    task_description: str,
    config: RunnableConfig | None = None,
) -> RunnableConfig:
    schema_name = schema.__name__ if schema is not None else "json"
    base_tags = [
        "yt-agent",
        f"selector:{selector}",
        f"schema:{schema_name}",
    ]
    base_metadata = {
        "selector": selector,
        "schema": schema_name,
        "task_description": task_description,
    }
    merged: RunnableConfig = {
        "run_name": f"yt_agent.{selector}.{schema_name}",
        "tags": list(base_tags),
        "metadata": dict(base_metadata),
    }
    if config:
        if config.get("run_name"):
            merged["run_name"] = config["run_name"]
        if config.get("tags"):
            merged["tags"] = list(dict.fromkeys([*base_tags, *config["tags"]]))
        if config.get("metadata"):
            merged["metadata"] = {**base_metadata, **config["metadata"]}
        for key in ("callbacks", "recursion_limit", "max_concurrency", "configurable", "run_id"):
            if key in config:
                merged[key] = config[key]
    return merged


def _dispatch_provider_json(
    rendered_prompt: str,
    *,
    selector: str,
    schema: type[BaseModel] | None,
    task_description: str,
    think: bool,
    num_ctx: int,
    num_predict: int,
    use_schema_for_ollama: bool,
    native_ollama: bool,
) -> str:
    import shorts_agent

    if selector not in SUPPORTED_SELECTORS:
        raise ValueError(f"Unsupported selector: {selector}")

    if selector == "gemini":
        if schema is None:
            raise ValueError("Gemini structured invocation requires a Pydantic schema.")
        return shorts_agent._request_gemini_json(rendered_prompt, schema, task_description)

    if selector == "openai":
        return shorts_agent._request_openai_json(rendered_prompt, task_description)

    if selector in {"copilot", "antigravity"}:
        if schema is None:
            raise ValueError(f"{selector.title()} structured invocation requires a Pydantic schema.")
        return shorts_agent._request_agent_json_with_retry(
            rendered_prompt, selector, schema, task_description
        )

    if native_ollama:
        import ollama_server

        ollama_server.start()
        chat_model = build_ollama_chat_model(
            num_ctx=num_ctx,
            num_predict=num_predict,
            reasoning=think,
        )
        if schema is not None and use_schema_for_ollama:
            structured_model = chat_model.with_structured_output(schema)
            result = structured_model.invoke(rendered_prompt)
            if isinstance(result, BaseModel):
                return result.model_dump_json()
            if isinstance(result, dict):
                return json.dumps(result, ensure_ascii=False)
            raise RuntimeError(
                f"Ollama ChatOllama returned unexpected structured output for {task_description}."
            )
        ai_message = chat_model.invoke(rendered_prompt)
        content = ai_message.content if isinstance(ai_message.content, str) else str(ai_message.content)
        if not content.strip():
            raise RuntimeError(
                f"Ollama ChatOllama returned empty text during {task_description}."
            )
        return content

    return shorts_agent._request_ollama_json(
        rendered_prompt,
        think=think,
        num_ctx=num_ctx,
        num_predict=num_predict,
        task_description=task_description,
        response_schema=schema if use_schema_for_ollama else None,
    )


def build_structured_json_chain(
    *,
    selector: str,
    schema: type[BaseModel] | None,
    task_description: str,
    system_message: str | None = None,
    think: bool = False,
    num_ctx: int = 4096,
    num_predict: int = 1024,
    use_schema_for_ollama: bool = True,
    native_ollama: bool | None = None,
) -> Runnable[dict[str, Any], str]:
    """Build a LangChain LCEL chain: ChatPromptTemplate | provider RunnableLambda."""
    prompt_template = build_structured_prompt(system_message)
    use_native = use_native_langchain_ollama() if native_ollama is None else native_ollama

    def _invoke(prompt_value: PromptValue) -> str:
        rendered = _prompt_value_to_text(prompt_value)
        return _dispatch_provider_json(
            rendered,
            selector=selector,
            schema=schema,
            task_description=task_description,
            think=think,
            num_ctx=num_ctx,
            num_predict=num_predict,
            use_schema_for_ollama=use_schema_for_ollama,
            native_ollama=use_native,
        )

    provider_runnable = RunnableLambda(_invoke).with_config(
        run_name=f"provider_dispatch.{selector}"
    )
    return prompt_template | provider_runnable


def invoke_structured_json(
    prompt: str,
    *,
    selector: str,
    schema: type[BaseModel] | None,
    task_description: str,
    system_message: str | None = None,
    think: bool = False,
    num_ctx: int = 4096,
    num_predict: int = 1024,
    use_schema_for_ollama: bool = True,
    native_ollama: bool | None = None,
    config: RunnableConfig | None = None,
) -> str:
    """Invoke the configured AI selector through a LangChain LCEL chain and return raw JSON."""
    normalize_langsmith_env()
    chain = build_structured_json_chain(
        selector=selector,
        schema=schema,
        task_description=task_description,
        system_message=system_message,
        think=think,
        num_ctx=num_ctx,
        num_predict=num_predict,
        use_schema_for_ollama=use_schema_for_ollama,
        native_ollama=native_ollama,
    )
    payload: dict[str, Any] = {"prompt": prompt}
    if system_message and system_message.strip():
        payload["system_message"] = system_message
    merged_config = _merge_runnable_config(
        selector=selector,
        schema=schema,
        task_description=task_description,
        config=config,
    )
    return chain.invoke(payload, config=merged_config)


def invoke_structured_model(
    prompt: str,
    *,
    selector: str,
    schema: type[ModelT],
    task_description: str,
    system_message: str | None = None,
    think: bool = False,
    num_ctx: int = 4096,
    num_predict: int = 1024,
    use_schema_for_ollama: bool = True,
    native_ollama: bool | None = None,
    config: RunnableConfig | None = None,
) -> ModelT:
    """Run prompt | provider | Pydantic parser as a single LangChain LCEL chain."""
    normalize_langsmith_env()
    json_chain = build_structured_json_chain(
        selector=selector,
        schema=schema,
        task_description=task_description,
        system_message=system_message,
        think=think,
        num_ctx=num_ctx,
        num_predict=num_predict,
        use_schema_for_ollama=use_schema_for_ollama,
        native_ollama=native_ollama,
    )

    def _parse(raw_json: str) -> ModelT:
        return schema.model_validate_json(raw_json)

    full_chain = json_chain | RunnableLambda(_parse).with_config(
        run_name=f"validate.{schema.__name__}"
    )
    payload: dict[str, Any] = {"prompt": prompt}
    if system_message and system_message.strip():
        payload["system_message"] = system_message
    merged_config = _merge_runnable_config(
        selector=selector,
        schema=schema,
        task_description=task_description,
        config=config,
    )
    return full_chain.invoke(payload, config=merged_config)


# --- LangChain @tool wrappers for YT_AGENT research & analytics ---


@tool("research_game_sources")
def research_game_sources_tool(game: str, topic_format: str = "lore") -> list[dict[str, Any]]:
    """Fetch citation-bearing gaming news and encyclopedia sources for a game and topic format."""
    import shorts_agent

    return shorts_agent.fetch_game_research(game, topic_format)


@tool("steam_breakouts")
def steam_breakouts_tool(hours: int = 72) -> dict[str, Any]:
    """Fetch current Steam top games, rank-climbing breakout games, and recent patch notes."""
    import game_recommendations

    return game_recommendations.steam_breakouts(hours=hours)


@tool("live_gaming_trends")
def live_gaming_trends_tool() -> str:
    """Fetch live gaming RSS headlines, Reddit signals, Steam charts, and YouTube Gaming trends."""
    import shorts_agent

    return shorts_agent.fetch_live_internet_trends()


@tool("channel_analytics_context")
def channel_analytics_tool() -> str:
    """Read the 90-day YouTube channel analytics summary when OAuth credentials are available."""
    import shorts_agent

    return shorts_agent.fetch_channel_analytics_context()


def get_research_tools() -> list[BaseTool]:
    """Return all registered LangChain tools for YT_AGENT research workflows."""
    return [
        research_game_sources_tool,
        steam_breakouts_tool,
        live_gaming_trends_tool,
        channel_analytics_tool,
    ]


def _package_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def normalize_langsmith_env() -> None:
    """Prevent LangSmith EnvAddressError when both Agent address and Project env vars are set."""
    has_agent_address = bool(
        os.getenv("LANGSMITH_AGENT_ID", "").strip()
        and os.getenv("LANGSMITH_AGENT_ENVIRONMENT", "").strip()
    )
    if has_agent_address:
        os.environ.pop("LANGSMITH_PROJECT", None)
        os.environ.pop("LANGCHAIN_PROJECT", None)


def _langsmith_tracing_enabled() -> bool:
    for key in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2"):
        if os.getenv(key, "").strip().lower() in {"1", "true", "yes"}:
            return True
    return False


def flush_traces() -> None:
    """Flush any pending LangChain/LangSmith background trace uploads before process exit."""
    if not _langsmith_tracing_enabled():
        return
    try:
        from langchain_core.tracers.langchain import wait_for_all_tracers

        wait_for_all_tracers()
    except Exception:
        pass


normalize_langsmith_env()
atexit.register(flush_traces)


def runtime_status() -> dict[str, Any]:
    """Report installed LangChain/LangGraph versions, tracing config, and registered tools."""
    return {
        "packages": {
            "langchain-core": _package_version("langchain-core"),
            "langchain-ollama": _package_version("langchain-ollama"),
            "langgraph": _package_version("langgraph"),
            "langgraph-checkpoint-sqlite": _package_version("langgraph-checkpoint-sqlite"),
        },
        "native_langchain_ollama": use_native_langchain_ollama(),
        "langsmith_tracing": _langsmith_tracing_enabled(),
        "tools": [item.name for item in get_research_tools()],
    }
