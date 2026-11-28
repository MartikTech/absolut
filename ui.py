import sys

from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.prompt import Prompt
from rich.rule import Rule
from rich.tree import Tree

from errors import AgentError

ICONS = {"pending": "○", "running": "◐", "done": "●", "failed": "✗", "skipped": "–"}
COLORS = {"pending": "dim", "running": "cyan", "done": "green", "failed": "red", "skipped": "yellow"}


class UI:
    def __init__(self):
        self.console = Console()
        self.interactive = sys.stdin.isatty() and sys.stdout.isatty()

    def _icon(self, status):
        return f"[{COLORS.get(status, 'dim')}]{ICONS.get(status, '?')}[/]"

    def banner(self, cfg, probe):
        fallbacks = ", ".join(cfg.free_models) if cfg.free_models else "none configured"
        lines = [
            f"[bold]Primary model[/]    {escape(cfg.model)}",
            f"[bold]Free fallback[/]    {escape(fallbacks)}",
            f"[bold]Platform[/]         {escape(probe['platform'])}",
            f"[bold]Desktop backend[/]  {escape(probe['backend'])}",
            f"[bold]Memory[/]           {escape(str(cfg.memory_path))}",
        ]
        if probe.get("problem"):
            lines.append(f"[yellow]Desktop problem:[/] {escape(probe['problem'])}")
        if cfg.dry_run:
            lines.append("[yellow]DRY RUN: screen and input are simulated; shell commands are real.[/]")
        lines.append("[dim]Type a task, or /help for commands.[/]")
        self.console.print(Panel("\n".join(lines), title="[bold]✻ Desktop Agent[/]",
                                 border_style="cyan", padding=(0, 1)))

    def help(self):
        self.console.print(Panel(
            "/status   models, desktop backend, memory and usage\n"
            "/models   state of every model route (ready, cooling down, unavailable)\n"
            "/memory   the methods the agent has learned, best first\n"
            "/usage    tokens and model switches this session\n"
            "/forget   erase all learned methods and history\n"
            "/clear    clear the screen\n"
            "/exit     quit\n\n"
            "Anything else is a task. Example: open firefox and go to github.com",
            title="Commands", border_style="cyan"))

    def user(self, text):
        self.console.print(f"\n[bold]❯[/] {escape(text)}")

    def info(self, text):
        self.console.print(f"[dim]{escape(text)}[/]")

    def warn(self, text):
        self.console.print(f"[yellow]⚠ {escape(text)}[/]")

    def working(self, text):
        return self.console.status(f"[cyan]{escape(text)}…[/]", spinner="dots")

    def thought(self, text):
        self.console.print(f"[dim italic]✻ {escape(text)}[/]")

    def plan(self, plan):
        tree = Tree(f"[bold]Plan[/] — {escape(plan.objective[:90])}")
        for stage in plan.stages:
            branch = tree.add(f"{self._icon(stage.status)} [bold]{stage.index}. {escape(stage.title)}[/]")
            branch.add(f"[dim]pre: {escape(stage.precondition)}[/]")
            for step in stage.steps:
                branch.add(f"{self._icon(step.status)} {step.index}. {escape(step.title)} "
                           f"[dim][{escape(step.category)}][/]")
            branch.add(f"[dim]post: {escape(stage.postcondition)}[/]")
        self.console.print(tree)

    def stage_start(self, stage, total):
        self.console.print(Rule(f"Stage {stage.index}/{total}: {escape(stage.title)}", style="cyan"))

    def stage_done(self, stage):
        self.console.print(f"[green]✓ stage {stage.index} done[/]")

    def stage_failed(self, stage, reason):
        self.console.print(f"[red]✗ stage {stage.index} failed:[/] {escape(reason)}")

    def step_start(self, step):
        self.console.print(f"  [cyan]◐[/] [dim]{step.index}.[/] {escape(step.title)}")

    def step_done(self, step):
        self.console.print(f"  [green]●[/] [dim]{step.index}. done[/]")

    def tool(self, label, result):
        self.console.print(f"[bold]⏺[/] {escape(label)}")
        lines = result.output.splitlines() or [""]
        color = "green" if result.ok else "red"
        for i, line in enumerate(lines[:6]):
            prefix = "  ⎿  " if i == 0 else "     "
            self.console.print(f"[{color}]{prefix}{escape(line[:300])}[/]")
        if len(lines) > 6:
            self.console.print(f"[dim]     … {len(lines) - 6} more lines[/]")

    def error(self, exc):
        if isinstance(exc, AgentError):
            self.console.print(Panel(escape(exc.render()), title="[red]error[/]",
                                     border_style="red", padding=(0, 1)))
        else:
            self.console.print(f"[red]error:[/] {escape(str(exc))}")

    def summary(self, outcome, stats):
        self.console.print(Rule(
            f"{escape(outcome)} · {stats['calls']} model calls · "
            f"{stats['prompt_tokens']} in / {stats['completion_tokens']} out tokens · "
            f"{stats['switches']} switches", style="dim"))

    def confirm(self, question):
        if not self.interactive:
            return False
        self.console.print(Panel(escape(question), border_style="yellow"))
        return Prompt.ask("Allow?", choices=["y", "n"], default="n") == "y"

    def ask_choice(self, question, options):
        self.console.print(f"\n[yellow]?[/] {escape(question)}")
        for i, option in enumerate(options, 1):
            self.console.print(f"  {i}. {option}")
        picked = Prompt.ask("Choose", choices=[str(i) for i in range(1, len(options) + 1)],
                            default="1")
        return options[int(picked) - 1]

    def status(self, cfg, probe, memory_stats, llm):
        rows = "\n".join(f"  {label:<6} {escape(model):<45} {state}"
                         for label, model, state in llm.route_states())
        self.console.print(Panel(
            f"[bold]Platform[/]  {escape(probe['platform'])}\n"
            f"[bold]Backend[/]   {escape(probe['backend'])}\n"
            f"[bold]Memory[/]    {memory_stats['methods']} methods, "
            f"{memory_stats['episodes']} episodes, {memory_stats['failures']} failures\n"
            f"[bold]Routes[/]\n{rows}",
            title="Status", border_style="cyan"))

    def memory_view(self, rows):
        if not rows:
            self.info("Nothing learned yet. Run a few tasks first.")
            return
        for category, summary, ok, bad in rows:
            self.console.print(f"[cyan]{escape(category)}[/]  {escape(summary)}  "
                               f"[dim](worked {ok}x, failed {bad}x)[/]")