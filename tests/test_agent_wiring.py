"""Testy zapojenia agenta - nevolaju LLM ani siet."""

import sys

from ff_agent import agent as agent_module
from ff_agent.agent import _mcp_server_config, build_llm
from ff_agent.prompts import SYSTEM_PROMPT


def test_mcp_server_config_points_to_our_module():
    config = _mcp_server_config()["forexfactory"]
    assert config["command"] == sys.executable
    assert config["args"] == ["-m", "ff_agent.mcp_server"]
    assert config["transport"] == "stdio"


def test_pythonpath_contains_src():
    env = _mcp_server_config()["forexfactory"]["env"]
    assert "src" in env["PYTHONPATH"]


def test_temperature_not_sent_by_default(monkeypatch):
    """Sonnet 5 a novsie vratia 400, ak dostanu `temperature`."""
    captured = {}
    monkeypatch.setattr(agent_module, "ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setattr(agent_module, "LLM_TEMPERATURE", None)
    monkeypatch.setattr(
        agent_module, "ChatAnthropic", lambda **kw: captured.update(kw) or object()
    )

    build_llm()
    assert "temperature" not in captured
    assert captured["model"] and captured["max_tokens"]


def test_temperature_sent_when_explicitly_configured(monkeypatch):
    captured = {}
    monkeypatch.setattr(agent_module, "ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setattr(agent_module, "LLM_TEMPERATURE", 0.7)
    monkeypatch.setattr(
        agent_module, "ChatAnthropic", lambda **kw: captured.update(kw) or object()
    )

    build_llm()
    assert captured["temperature"] == 0.7


def test_system_prompt_defines_important_events_as_red():
    """Kluc celeho zadania: 'dolezite' == cervene == impact high."""
    lowered = SYSTEM_PROMPT.lower()
    assert "cervene" in lowered
    assert "get_high_impact_events" in SYSTEM_PROMPT
    assert "open detail" in lowered
    assert "nevymyslaj" in lowered  # zakaz halucinacii
