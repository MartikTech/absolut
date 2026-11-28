import base64
import re
import subprocess
import time
from dataclasses import dataclass

from errors import AgentError
from memory import signature  # noqa: F401  (re-exported for convenience)
from planner import build_plan, revise_plan

FATAL = {"E_DESKTOP_MISSING", "E_DESKTOP_PERMISSION"}
MAX_REVISIONS = 3
TAIL = 1500

DANGEROUS = re.compile(
    r"(rm\s+-\w*r\w*f|rm\s+-\w*f\w*r|\bmkfs|\bdd\s+if=|\bshutdown\b|\breboot\b|\bpoweroff\b"
    r"|\bsudo\b|chmod\s+-R\s+777|\bdel\s+/[sfq]|\brmdir\s+/s|\bformat\s+[a-z]:"
    r"|\breg\s+delete\b|Remove-Item\b)",
    re.I,
)


def tail(text, limit=TAIL):
    text = text or ""
    return text if len(text) <= limit else "..." + text[-limit:]


def describe(action):
    kind = action["type"]
    if kind == "move_mouse":
        return f"move ({action['x']},{action['y']})"
    if kind == "click":
        extra = f" x{action['clicks']}" if action.get("clicks", 1) != 1 else ""
        return f"{action.get('button', 'left')} click ({action['x']},{action['y']}){extra}"
    if kind == "type":
        return f"type {len(str(action['text']))} characters"
    if kind == "hotkey":
        return "hotkey " + "+".join(action["keys"])
    if kind == "press_key":
        return f"press {action['key']}"
    if kind == "wait":
        return f"wait {action['seconds']:g}s"
    if kind == "run_command":
        return "shell: " + str(action["command"])[:100]
    return kind


@dataclass
class ActionResult:
    ok: bool
    output: str
    code: str = None


class Agent:
    def __init__(self, cfg, llm, memory, desktop, ui):
        self.cfg = cfg
        self.llm = llm
        self.memory = memory
        self.desktop = desktop
        self.ui = ui
        self.desktop_name = desktop.probe()["platform"]
        self.objective = ""
        self.plan = None
        self.budget = 0
        self.last_outcome = ""

    # ------------------------------------------------------------------ tasks
    def run(self, objective):
        self.objective = objective
        self.budget = self.cfg.max_actions
        self.ui.user(objective)

        context = self.memory.context_for(objective)
        if self.last_outcome:
            context = (context + "\n" if context else "") + f"Last task outcome: {self.last_outcome}"

        outcome = "interrupted"
        try:
            with self.ui.working("Planning"):
                self.plan = build_plan(self.llm, objective, context, self.desktop_name)
            self.ui.plan(self.plan)
            outcome = self._execute_plan(self.plan)
        except AgentError as exc:
            self.ui.error(exc)
            outcome = f"error {exc.code}"
        finally:
            self.memory.log_episode(objective, outcome)
            self.last_outcome = f"{outcome} ({objective[:80]})"

        self.ui.summary(outcome, self.llm.stats)
        return outcome

    def _execute_plan(self, plan, revisions=0):
        self.plan = plan
        for stage in plan.stages:
            while True:
                stage.status = "running"
                self.ui.stage_start(stage, len(plan.stages))
                ok, reason = self._run_stage(stage)
                if ok:
                    stage.status = "done"
                    self.ui.stage_done(stage)
                    break

                stage.status = "failed"
                self.ui.stage_failed(stage, reason)
                if not self.ui.interactive:
                    return f"stopped: stage {stage.index} failed"

                choice = self.ui.ask_choice(
                    "What should I do?",
                    ["retry this stage", "revise the remaining plan", "skip this stage", "stop"],
                )
                if choice == "retry this stage":
                    for step in stage.steps:
                        step.status = "pending"
                    continue
                if choice == "skip this stage":
                    stage.status = "skipped"
                    break
                if choice == "stop":
                    return f"stopped at stage {stage.index}"

                if revisions >= MAX_REVISIONS:
                    self.ui.warn("revision limit reached; stopping here")
                    return "stopped: revision limit"
                try:
                    revised = revise_plan(self.llm, plan, stage, reason, self.desktop_name)
                except AgentError as exc:
                    self.ui.error(exc)
                    return "stopped: revision failed"
                self.ui.plan(revised)
                return self._execute_plan(revised, revisions + 1)
        return "completed"

    def _run_stage(self, stage):
        for step in stage.steps:
            if step.status == "done":
                continue
            step.status = "running"
            step.attempts += 1
            self.ui.step_start(step)
            ok, reason = self._run_step(step, stage)
            if not ok:
                step.status = "failed"
                return False, f"step {step.index} '{step.title}': {reason}"
            step.status = "done"
            self.ui.step_done(step)
        return True, ""

    # ------------------------------------------------------------------ steps
    def _run_step(self, step, stage):
        log, used = [], []
        methods = self.memory.best_methods(step.category)

        for number in range(1, self.cfg.max_actions_per_step + 1):
            if self.budget <= 0:
                raise AgentError("E_BUDGET_EXHAUSTED",
                                 f"{self.cfg.max_actions} actions used for this task")

            with self.ui.working("Looking at the screen"):
                shot = self.desktop.capture()
            prompt = self._step_prompt(stage, step, methods, log)
            image = base64.b64encode(shot.png).decode("ascii")

            try:
                with self.ui.working("Thinking"):
                    decision = self.llm.decide(prompt, image)
            except AgentError as exc:
                if exc.code != "E_LLM_BAD_RESPONSE":
                    raise
                log.append("(your last reply was not usable; asking again)")
                continue

            thought = decision.get("thought", "")
            status = decision["status"]
            if thought:
                self.ui.thought(thought)

            if status == "complete":
                if not str(decision.get("evidence", "")).strip():
                    log.append("You reported complete without evidence. State what proves it.")
                    continue
                self.memory.record_method(step.category, used, True)
                return True, ""

            if status == "blocked":
                self.memory.log_failure("E_STEP_BLOCKED", step.category, step.title, thought)
                self.memory.record_method(step.category, used, False)
                return False, thought or "the model reported it is blocked"

            try:
                native = self._native(decision["action"], shot)
            except AgentError as exc:
                log.append(f"{exc.code}: {exc.detail}")
                continue

            result = self._execute(native)
            self.budget -= 1
            used.append(native)
            self.ui.tool(describe(native), result)
            if not result.ok:
                self.memory.log_failure(result.code or "E_UNKNOWN", step.category,
                                        step.title, result.output)
            log.append(f"{number}. {describe(native)} -> "
                       f"{'ok' if result.ok else 'FAILED'}: {result.output[:600]}")
            if result.code in FATAL:
                raise AgentError(result.code, result.output, step=step.title)

        self.memory.log_failure("E_STEP_EXHAUSTED", step.category, step.title,
                                f"{self.cfg.max_actions_per_step} actions used")
        self.memory.record_method(step.category, used, False)
        return False, f"used all {self.cfg.max_actions_per_step} actions without completing"

    def _step_prompt(self, stage, step, methods, log):
        nxt = stage.steps[step.index] if step.index < len(stage.steps) else None
        lines = [
            f"Overall objective: {self.objective}",
            f"Platform: {self.desktop_name}",
            f"Stage {stage.index} of {len(self.plan.stages)}: {stage.title}",
            f"  precondition: {stage.precondition}",
            f"  postcondition: {stage.postcondition}",
            f"Current step {step.index} of {len(stage.steps)} [{step.category}]: {step.title}",
            f"  expected result: {step.expected or 'not specified'}",
        ]
        if nxt:
            lines.append(f"Next step after this one: {nxt.title}")
        if methods:
            lines.append("Methods that worked before for this kind of step "
                         "(cheapest first; use one if it fits the screen you see):")
            for method in methods:
                lines.append(f"  - {method['summary']} "
                             f"(worked {method['successes']}x, failed {method['failures']}x)")
        else:
            lines.append("No stored methods for this kind of step yet. "
                         "Choose the cheapest reliable method.")
        lines.append("Actions taken in this step so far:")
        recent = log[-8:]
        lines.extend(f"  {entry}" for entry in recent) if recent else lines.append("  none yet")
        lines.append("Look at the screenshot and return the JSON decision.")
        return "\n".join(lines)

    # ------------------------------------------------------------- actions
    def _native(self, action, shot):
        kind = action["type"]
        native = dict(action)
        try:
            if kind in ("move_mouse", "click"):
                x = int(round(float(action["x"])))
                y = int(round(float(action["y"])))
                if not (0 <= x < shot.sent_width and 0 <= y < shot.sent_height):
                    raise AgentError(
                        "E_ACTION_INVALID",
                        f"({x},{y}) is outside the {shot.sent_width}x{shot.sent_height} "
                        "screenshot you were shown")
                native["x"] = round(x * shot.width / shot.sent_width)
                native["y"] = round(y * shot.height / shot.sent_height)
                native["clicks"] = max(1, min(int(action.get("clicks", 1) or 1), 3))
                native["button"] = str(action.get("button", "left")).lower()
                if native["button"] not in ("left", "right", "middle"):
                    raise AgentError("E_ACTION_INVALID",
                                     f"button {native['button']!r} is not left, right or middle")
            elif kind == "wait":
                native["seconds"] = min(max(float(action.get("seconds", 1)), 0.0), 30.0)
            elif kind == "hotkey":
                native["keys"] = [str(k).lower() for k in action["keys"]]
        except (TypeError, ValueError) as exc:
            raise AgentError("E_ACTION_INVALID", f"{kind} has a bad value: {exc}")
        return native

    def _execute(self, a):
        kind = a["type"]
        try:
            if kind == "move_mouse":
                self.desktop.move(a["x"], a["y"])
                return ActionResult(True, f"moved to ({a['x']},{a['y']})")
            if kind == "click":
                self.desktop.click(a["x"], a["y"], a["button"], a["clicks"])
                return ActionResult(True, f"clicked ({a['x']},{a['y']})")
            if kind == "type":
                self.desktop.type_text(str(a["text"]))
                return ActionResult(True, f"typed {len(str(a['text']))} characters")
            if kind == "hotkey":
                self.desktop.hotkey(a["keys"])
                return ActionResult(True, "pressed " + "+".join(a["keys"]))
            if kind == "press_key":
                self.desktop.press_key(str(a["key"]).lower())
                return ActionResult(True, f"pressed {a['key']}")
            if kind == "wait":
                time.sleep(a["seconds"])
                return ActionResult(True, f"waited {a['seconds']:g}s")
            if kind == "run_command":
                return self._run_command(str(a["command"]))
        except AgentError as exc:
            return ActionResult(False, exc.detail or exc.title, exc.code)
        return ActionResult(False, f"unknown action {kind}", "E_ACTION_INVALID")

    def _run_command(self, command):
        if DANGEROUS.search(command):
            if not self.ui.interactive:
                return ActionResult(False, f"refused without confirmation: {command[:120]}",
                                    "E_COMMAND_BLOCKED")
            if not self.ui.confirm(f"Model wants to run a potentially destructive command:\n{command}"):
                return ActionResult(False, "you refused this command", "E_COMMAND_BLOCKED")
        try:
            proc = subprocess.run(
                command, shell=True, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=self.cfg.command_timeout,
            )
        except subprocess.TimeoutExpired:
            return ActionResult(False,
                                f"no finish within {self.cfg.command_timeout}s: {command[:120]}",
                                "E_COMMAND_TIMEOUT")
        except OSError as exc:
            return ActionResult(False, f"could not start the shell: {exc}", "E_COMMAND_FAILED")

        out = (proc.stdout or "").strip()
        err = (proc.stderr or "").strip()
        if proc.returncode != 0:
            return ActionResult(False,
                                f"exit code {proc.returncode}\nstderr: {tail(err)}\nstdout: {tail(out)}",
                                "E_COMMAND_FAILED")
        return ActionResult(True, f"exit 0\n{tail(out) or '(no output)'}")