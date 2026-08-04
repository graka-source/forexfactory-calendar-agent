"""LangGraph agent, ktory pouziva nastroje z vlastneho MCP servera.

Architektura::

    pouzivatel -> LangGraph ReAct agent (Claude) -> MCP klient (stdio)
                                                 -> ff_agent.mcp_server
                                                 -> ForexFactory (JSON + HTML)

Agent je postaveny na ``langgraph.prebuilt.create_react_agent`` - graf so
slucou *model -> tools -> model*, ktory sa ukonci, ked model prestane volat
nastroje. Historia konverzacie sa uklada cez checkpointer (thread_id).
"""

from __future__ import annotations

import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator, Optional

from langchain_anthropic import ChatAnthropic
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_mcp_adapters.client import MultiServerMCPClient
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.prebuilt import create_react_agent

from .config import (
    ANTHROPIC_API_KEY,
    LLM_MAX_TOKENS,
    LLM_MODEL,
    LLM_TEMPERATURE,
    PROJECT_ROOT,
    diagnose_env,
)
from .prompts import SYSTEM_PROMPT

SRC_DIR = PROJECT_ROOT / "src"


def _mcp_server_config() -> dict:
    """Konfiguracia stdio spojenia na nas MCP server."""
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        [str(SRC_DIR), env.get("PYTHONPATH", "")]
    ).strip(os.pathsep)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return {
        "forexfactory": {
            "command": sys.executable,
            "args": ["-m", "ff_agent.mcp_server"],
            "transport": "stdio",
            "cwd": str(PROJECT_ROOT),
            "env": env,
        }
    }


def build_llm() -> ChatAnthropic:
    if not ANTHROPIC_API_KEY:
        raise RuntimeError(
            "Chyba ANTHROPIC_API_KEY.\n\n"
            + diagnose_env()
            + "\n\nKluc ziskas na https://console.anthropic.com -> API Keys."
        )
    kwargs = {
        "model": LLM_MODEL,
        "max_tokens": LLM_MAX_TOKENS,
        "api_key": ANTHROPIC_API_KEY,
    }
    # `temperature` posielame len ked je vyslovne nastavena - novsie modely
    # ho odmietaju chybou 400 "temperature is deprecated for this model".
    if LLM_TEMPERATURE is not None:
        kwargs["temperature"] = LLM_TEMPERATURE
    return ChatAnthropic(**kwargs)


@asynccontextmanager
async def build_agent(use_memory: bool = True) -> AsyncIterator[tuple]:
    """Async context manager, ktory vytvori agenta aj s MCP nastrojmi.

    Yielduje ``(agent, tools)``.
    """
    client = MultiServerMCPClient(_mcp_server_config())
    tools = await client.get_tools()
    agent = create_react_agent(
        model=build_llm(),
        tools=tools,
        prompt=SYSTEM_PROMPT,
        checkpointer=InMemorySaver() if use_memory else None,
    )
    try:
        yield agent, tools
    finally:  # MultiServerMCPClient si subprocesy zatvara sam pri GC
        pass


async def ask(agent, question: str, thread_id: str = "default", verbose: bool = False) -> str:
    """Polozi agentovi otazku a vrati finalnu textovu odpoved."""
    config = {"configurable": {"thread_id": thread_id}, "recursion_limit": 30}
    result = await agent.ainvoke({"messages": [HumanMessage(content=question)]}, config)

    messages = result["messages"]
    if verbose:
        for message in messages:
            if isinstance(message, AIMessage) and message.tool_calls:
                for call in message.tool_calls:
                    print(f"  [tool] {call['name']}({call['args']})", file=sys.stderr)
            elif isinstance(message, ToolMessage):
                preview = str(message.content)[:200].replace("\n", " ")
                print(f"  [<-  ] {preview}...", file=sys.stderr)

    final = messages[-1]
    content = final.content
    if isinstance(content, list):  # Anthropic vracia bloky
        return "".join(
            block.get("text", "") for block in content if isinstance(block, dict)
        ).strip()
    return str(content).strip()


async def render_graph(agent) -> Optional[str]:
    """Vrati Mermaid diagram grafu agenta (pouzitelne do dokumentacie)."""
    try:
        return agent.get_graph().draw_mermaid()
    except Exception:  # pragma: no cover
        return None
