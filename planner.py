import re
from dataclasses import dataclass, field

from errors import AgentError
from llm import PLANNER_PROMPT

MAX_STAGES = 12
MAX_STEPS = 8


def slug(text, fallback="general"):
    value = re.sub(r"[^a-z0-9]+", "_", str(text).lower()).strip("_")
    return value[:40] or fallback


@dataclass
class Step:
    index: int
    title: str
    expected: str
    category: str
    status: str = "pending"      # pending, running, done, failed, skipped
    attempts: int = 0


@dataclass
class Stage:
    index: int
    title: str
    precondition: str
    postcondition: str
    steps: list = field(default_factory=list)
    status: str = "pending"


@dataclass
class Plan:
    objective: str
    stages: list = field(default_factory=list)


def _text(data, key, default=""):
    value = data.get(key, default) if isinstance(data, dict) else default
    return str(value if value is not None else default).strip()


def parse_plan(objective, data):
    if not isinstance(data, dict) or not isinstance(data.get("stages"), list) or not data["stages"]:
        raise AgentError("E_PLAN_INVALID", "the reply had no non-empty 'stages' list")

    stages = []
    for s_index, raw_stage in enumerate(data["stages"][:MAX_STAGES], 1):
        if not isinstance(raw_stage, dict):
            raise AgentError("E_PLAN_INVALID", f"stage {s_index} is not an object")
        raw_steps = raw_stage.get("steps")
        if not isinstance(raw_steps, list) or not raw_steps:
            raise AgentError("E_PLAN_INVALID", f"stage {s_index} has no steps")

        steps = []
        for t_index, raw_step in enumerate(raw_steps[:MAX_STEPS], 1):
            if not isinstance(raw_step, dict):
                raise AgentError("E_PLAN_INVALID", f"stage {s_index} step {t_index} is not an object")
            title = _text(raw_step, "title")
            if not title:
                raise AgentError("E_PLAN_INVALID", f"stage {s_index} step {t_index} has no title")
            steps.append(Step(t_index, title, _text(raw_step, "expected"),
                              slug(_text(raw_step, "category"))))

        stages.append(Stage(
            s_index,
            _text(raw_stage, "title") or f"Stage {s_index}",
            _text(raw_stage, "precondition") or "none",
            _text(raw_stage, "postcondition") or "all steps done",
            steps,
        ))
    return Plan(objective, stages)


def build_plan(llm, objective, context, platform_name):
    user = (f"Platform: {platform_name}\n"
            f"Objective: {objective}\n\n"
            f"Context from earlier tasks:\n{context or 'none'}")
    return parse_plan(objective, llm.json_call(PLANNER_PROMPT, user, max_tokens=2000))


def revise_plan(llm, plan, failed_stage, reason, platform_name):
    done = [s.title for s in plan.stages if s.status == "done"]
    user = (f"Platform: {platform_name}\n"
            f"Objective: {plan.objective}\n"
            f"Stages already completed: {done or 'none'}\n"
            f"Stage that failed: {failed_stage.title}\n"
            f"Failure reason: {reason}\n\n"
            "Plan ONLY the remaining work so the objective can still be reached. "
            "Do not repeat completed stages. Use a different method than the one that failed.")
    return parse_plan(plan.objective, llm.json_call(PLANNER_PROMPT, user, max_tokens=2000))