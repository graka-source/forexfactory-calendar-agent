"""CLI rozhranie agenta.

Priklady::

    python -m ff_agent.cli                                  # interaktivny chat
    python -m ff_agent.cli -q "Ake dolezite udalosti su zajtra?"
    python -m ff_agent.cli --tools                           # zoznam MCP nastrojov
    python -m ff_agent.cli --graph                           # Mermaid diagram grafu
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from .agent import ask, build_agent, render_graph

BANNER = """
╔══════════════════════════════════════════════════════════════╗
║   ForexFactory Calendar Agent  ·  LangGraph + MCP + Claude   ║
╠══════════════════════════════════════════════════════════════╣
║  Skus napr.:                                                 ║
║   • Ake dolezite udalosti nas cakaju tento tyzden?           ║
║   • Co je zajtra v kalendari pre USD?                        ║
║   • Vysvetli mi Non-Farm Employment Change.                  ║
║   • Preco traderi sleduju ISM Manufacturing PMI?             ║
║                                                              ║
║  Prikazy: /exit ukonci,  /new zacne novu konverzaciu         ║
╚══════════════════════════════════════════════════════════════╝
"""


async def run_once(question: str, verbose: bool) -> None:
    async with build_agent() as (agent, _tools):
        print(await ask(agent, question, verbose=verbose))


async def run_chat(verbose: bool) -> None:
    print(BANNER)
    async with build_agent() as (agent, tools):
        print(f"MCP nastroje ({len(tools)}): {', '.join(t.name for t in tools)}\n")
        thread = "chat-1"
        counter = 1
        while True:
            try:
                question = input("Ty > ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not question:
                continue
            if question in {"/exit", "/quit", "exit", "quit"}:
                break
            if question == "/new":
                counter += 1
                thread = f"chat-{counter}"
                print("(nova konverzacia)\n")
                continue
            try:
                answer = await ask(agent, question, thread_id=thread, verbose=verbose)
            except Exception as exc:  # noqa: BLE001 - CLI nesmie spadnut
                print(f"Chyba: {exc}\n", file=sys.stderr)
                continue
            print(f"\nAgent > {answer}\n")
    print("Dovidenia.")


async def list_tools() -> None:
    async with build_agent(use_memory=False) as (_agent, tools):
        for tool in tools:
            print(f"- {tool.name}\n    {(tool.description or '').strip().splitlines()[0]}")


async def show_graph() -> None:
    async with build_agent(use_memory=False) as (agent, _tools):
        print(await render_graph(agent) or "(graf sa nepodarilo vykreslit)")


def main() -> None:
    parser = argparse.ArgumentParser(description="ForexFactory kalendarovy agent")
    parser.add_argument("-q", "--question", help="Polozi jednu otazku a skonci.")
    parser.add_argument("-v", "--verbose", action="store_true", help="Vypise volania nastrojov.")
    parser.add_argument("--tools", action="store_true", help="Vypise dostupne MCP nastroje.")
    parser.add_argument("--graph", action="store_true", help="Vypise Mermaid diagram grafu.")
    args = parser.parse_args()

    if args.tools:
        asyncio.run(list_tools())
    elif args.graph:
        asyncio.run(show_graph())
    elif args.question:
        asyncio.run(run_once(args.question, args.verbose))
    else:
        asyncio.run(run_chat(args.verbose))


if __name__ == "__main__":
    main()
