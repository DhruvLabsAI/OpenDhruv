"""Terminal chat client, handy over SSH. The Dhruv server must be running.

Usage: python apps/cli.py [--new] [--project NAME] [--url http://127.0.0.1:8766]
"""

from __future__ import annotations

import argparse

import httpx
from rich.console import Console
from rich.markdown import Markdown

from dhruv.config import get_settings

console = Console()


def chat(client: httpx.Client, project: str, new: bool) -> None:
    conversation_id = None
    if not new:
        recent = client.get("/api/conversations", params={"project": project, "limit": 1}).raise_for_status().json()
        conversation_id = recent[0]["id"] if recent else None
    console.print("[bold cyan]Dhruv[/bold cyan]  (type 'exit' to quit)\n")
    while True:
        try:
            text = console.input("[bold green]you>[/bold green] ").strip()
        except (EOFError, KeyboardInterrupt):
            return
        if text.lower() in {"exit", "quit"}:
            return
        if not text:
            continue
        response = client.post(
            "/api/chat", json={"text": text, "conversation_id": conversation_id, "project": project}
        )
        if response.is_error:
            console.print(f"[red]{response.json().get('detail', response.status_code)}[/red]\n")
            continue
        data = response.json()
        conversation_id = data["conversation_id"]
        console.print("[bold magenta]dhruv>[/bold magenta]")
        console.print(Markdown(data["reply"]))
        console.print()


def main() -> None:
    parser = argparse.ArgumentParser(description="Dhruv terminal chat")
    parser.add_argument("--project", default="default")
    parser.add_argument("--new", action="store_true", help="start a new chat")
    parser.add_argument("--url", default="http://127.0.0.1:8766")
    args = parser.parse_args()

    token = get_settings().dhruv_access_token
    headers = {"authorization": f"Bearer {token}"} if token else {}
    try:
        with httpx.Client(base_url=args.url, headers=headers, timeout=120) as client:
            chat(client, args.project, args.new)
    except httpx.HTTPError as e:
        console.print(f"[red]Could not reach Dhruv at {args.url}: {e}[/red]")


if __name__ == "__main__":
    main()
