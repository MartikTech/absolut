import os
import sys
import traceback

from prompt_toolkit import PromptSession
from prompt_toolkit.history import FileHistory

from agent import Agent
from config import load_config
from desktop import Desktop
from errors import AgentError
from llm import LLM
from memory import Memory
from ui import UI


def run_task(text, ctx):
    try:
        ctx["agent"].run(text)
    except KeyboardInterrupt:
        ctx["ui"].warn("stopped by you; what was learned so far is saved")
    except AgentError as exc:
        ctx["ui"].error(exc)
    except Exception as exc:
        ctx["ui"].error(AgentError("E_UNKNOWN", f"{type(exc).__name__}: {exc}"))
        if os.getenv("AGENT_DEBUG"):
            traceback.print_exc()


def handle_command(text, ctx):
    """Returns False when the user asked to exit."""
    ui = ctx["ui"]
    cmd = text.split()[0].lower()
    if cmd in ("/exit", "/quit"):
        return False
    if cmd == "/help":
        ui.help()
    elif cmd == "/status":
        ui.status(ctx["cfg"], ctx["desktop"].probe(), ctx["memory"].stats(), ctx["llm"])
    elif cmd == "/models":
        for label, model, state in ctx["llm"].route_states():
            ui.console.print(f"{label:<8} {model:<45} {state}")
    elif cmd == "/memory":
        ui.memory_view(ctx["memory"].top_methods(15))
    elif cmd == "/usage":
        ui.summary("session totals", ctx["llm"].stats)
    elif cmd == "/forget":
        if ui.confirm("Erase all learned methods, episodes and failures?"):
            ctx["memory"].forget()
            ui.info("Memory erased.")
    elif cmd == "/clear":
        ui.console.clear()
    else:
        ui.warn(f"unknown command {cmd}. Try /help")
    return True


def main():
    ui = UI()
    try:
        cfg = load_config()
        llm = LLM(cfg, ui)
        memory = Memory(cfg.memory_path)
        desktop = Desktop(cfg)
    except AgentError as exc:
        ui.error(exc)
        return 1

    agent = Agent(cfg, llm, memory, desktop, ui)
    ctx = {"ui": ui, "cfg": cfg, "llm": llm, "memory": memory,
           "desktop": desktop, "agent": agent}
    ui.banner(cfg, desktop.probe())

    if len(sys.argv) > 1:
        run_task(" ".join(sys.argv[1:]), ctx)
        return 0

    session = PromptSession(history=FileHistory(str(cfg.history_path)))
    while True:
        try:
            text = session.prompt("❯ ").strip()
        except KeyboardInterrupt:
            continue
        except EOFError:
            break
        if not text:
            continue
        if text.startswith("/"):
            if not handle_command(text, ctx):
                break
            continue
        run_task(text, ctx)

    ui.info("bye")
    return 0


if __name__ == "__main__":
    sys.exit(main())