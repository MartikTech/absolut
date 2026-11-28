import json
import re
import time
from dataclasses import dataclass

from openai import APIConnectionError, APIStatusError, APITimeoutError, OpenAI

from errors import AgentError

PLANNER_PROMPT = """You are the planning module of a desktop automation agent.

Split the objective into ordered STAGES. Each stage is a meaningful milestone and has:
- a precondition: what must be true before the stage can start
- a postcondition: something observable on screen or in the shell that proves the stage is done
- 1 to 8 STEPS. Each step is one small, verifiable action or check, with:
  - title: what to do, concretely
  - expected: the observable result that proves the step worked
  - category: a snake_case label for the KIND of work, reused across tasks. Examples:
    open_application, navigate_web, type_text, fill_form, click_element, file_create,
    file_edit, run_shell, install_package, verify_visual, wait_for_load, git_operation

Rules:
- Split any step that could fail in two different ways into two steps.
- Prefer command-line methods when they are reliable for that platform.
- Include verification steps after anything that changes state.
- Do not invent credentials. If login is needed, add a step that asks the user (status blocked later).

Return ONLY this JSON object and nothing else:
{"stages":[{"title":"","precondition":"","postcondition":"",
  "steps":[{"title":"","expected":"","category":""}]}]}
"""

STEP_PROMPT = """You are the execution module of a desktop automation agent. You see the
current screen as a screenshot and you control the mouse, keyboard and shell through the
actions listed below. You work on ONE step at a time. The step belongs to a larger plan.

How to work:
1. Look at the screenshot first. Note which windows are open, which one has focus, and
   whether the expected target is visible.
2. Choose the cheapest reliable method, in this order:
   a. a shell command that does the job directly (launching an app, creating or reading a file,
      opening a URL with the system opener)
   b. a keyboard shortcut
   c. a click on a clearly visible element
   d. a sequence of small mouse actions
   Prefer a method listed as having worked before, unless the screen shows it cannot apply.
3. Do ONE action per reply. After it, you get the result and a new screenshot.
4. Never repeat an action that failed the same way. If an action had no visible effect, the
   target may be hidden, unfocused, or at different coordinates. Try a different approach.
5. Set status to "complete" only when the expected result is visibly true in the current
   screenshot or confirmed by command output. Put the concrete evidence in "evidence".
6. Set status to "blocked" only when you truly cannot proceed (for example a login is
   required, or a needed program is missing and cannot be installed). Explain why in "thought".

Coordinates are pixels in the screenshot you were given, origin at the top left.

Actions (use exactly these types and fields):
{"type":"move_mouse","x":0,"y":0}
{"type":"click","x":0,"y":0,"button":"left","clicks":1}
{"type":"type","text":"text to type"}
{"type":"hotkey","keys":["ctrl","l"]}
{"type":"press_key","key":"enter"}
{"type":"wait","seconds":2}
{"type":"run_command","command":"shell command"}

Use the shell syntax of the platform given in the user message.

Return exactly one JSON object and nothing else:
{"thought":"short reasoning about the screen and the choice",
 "status":"continue|complete|blocked",
 "evidence":"what proves completion (only when complete)",
 "action":{...} or null when status is complete or blocked}
"""

ACTION_FIELDS = {
    "move_mouse": ("x", "y"),
    "click": ("x", "y"),
    "type": ("text",),
    "hotkey": ("keys",),
    "press_key": ("key",),
    "wait": ("seconds",),
    "run_command": ("command",),
}
STATUSES = ("continue", "complete", "blocked")
CREDIT_WORDS = ("credit", "insufficient", "balance", "payment", "quota", "afford")
COOLDOWN_RATE = 60
COOLDOWN_ERROR = 20


def extract_json(text):
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.S)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(text[start:end + 1])
        except json.JSONDecodeError:
            pass
    raise ValueError("no JSON object found in the reply")


def validate_decision(data):
    if not isinstance(data, dict):
        raise ValueError("the top level is not a JSON object")
    status = str(data.get("status", "")).strip().lower()
    if status not in STATUSES:
        raise ValueError(f"status must be continue, complete or blocked, got {status!r}")
    data["status"] = status
    if status == "continue":
        action = data.get("action")
        if not isinstance(action, dict):
            raise ValueError("status continue needs an action object")
        kind = action.get("type")
        if kind not in ACTION_FIELDS:
            raise ValueError(f"unknown action type {kind!r}")
        missing = [f for f in ACTION_FIELDS[kind] if f not in action]
        if missing:
            raise ValueError(f"action {kind} is missing {', '.join(missing)}")
        if kind == "hotkey" and not isinstance(action["keys"], list):
            raise ValueError('hotkey keys must be a list such as ["ctrl","l"]')
    return data


@dataclass
class Route:
    label: str
    client: object
    model: str
    vision: bool

    @property
    def key(self):
        return f"{self.label}:{self.model}"


class LLM:
    def __init__(self, cfg, ui):
        self.ui = ui
        self.routes = [Route("primary", OpenAI(api_key=cfg.api_key, base_url=cfg.base_url,
                                               timeout=cfg.llm_timeout, max_retries=0),
                             cfg.model, cfg.primary_is_vision)]
        if cfg.free_models:
            free_client = OpenAI(api_key=cfg.free_api_key, base_url=cfg.free_base_url,
                                 timeout=cfg.llm_timeout, max_retries=0)
            for model in cfg.free_models:
                self.routes.append(Route("free", free_client, model, True))
        self.dead = set()
        self.cooldown = {}
        self.active = None
        self.stats = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "switches": 0}

    def route_states(self):
        now = time.time()
        rows = []
        for route in self.routes:
            if route.key in self.dead:
                state = "unavailable this session"
            elif now < self.cooldown.get(route.key, 0):
                state = f"cooling down {int(self.cooldown[route.key] - now)}s"
            else:
                state = "ready"
            rows.append((route.label, route.model, state))
        return rows

    def complete(self, system, user, *, need_vision=False, max_tokens=900):
        pool = [r for r in self.routes
                if r.key not in self.dead and (r.vision or not need_vision)]
        if not pool:
            code = "E_LLM_NO_VISION" if need_vision else "E_LLM_ALL_FAILED"
            raise AgentError(code, "no usable model left for this request",
                             hint=None if need_vision else None)

        ready = [r for r in pool if time.time() >= self.cooldown.get(r.key, 0)]
        if not ready:
            wait = min(self.cooldown[r.key] for r in pool) - time.time()
            if wait <= COOLDOWN_RATE + 5:
                self.ui.warn(f"all models are cooling down; waiting {wait:.0f}s")
                time.sleep(max(wait, 0))
                ready = [r for r in pool if time.time() >= self.cooldown.get(r.key, 0)]
            if not ready:
                raise AgentError("E_LLM_ALL_FAILED",
                                 "every model is cooling down; try again in a minute")

        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        problems = []
        for route in ready:
            try:
                resp = route.client.chat.completions.create(
                    model=route.model,
                    messages=messages,
                    max_tokens=max_tokens,
                    response_format={"type": "json_object"},
                )
            except APIStatusError as exc:
                problems.append(self._handle_status(route, exc))
                self.stats["switches"] += 1
                self.ui.warn(f"{route.model} failed, trying the next model")
                continue
            except (APIConnectionError, APITimeoutError) as exc:
                self.cooldown[route.key] = time.time() + COOLDOWN_ERROR
                problems.append(f"[E_LLM_UPSTREAM] {route.model}: could not connect or timed out "
                                f"({type(exc).__name__}). Check your network and base URL.")
                self.stats["switches"] += 1
                continue

            self.stats["calls"] += 1
            if getattr(resp, "usage", None):
                self.stats["prompt_tokens"] += resp.usage.prompt_tokens or 0
                self.stats["completion_tokens"] += resp.usage.completion_tokens or 0
            text = (resp.choices[0].message.content or "").strip()
            if not text:
                problems.append(f"[E_LLM_BAD_RESPONSE] {route.model}: empty reply")
                continue
            self.active = route
            return text

        raise AgentError("E_LLM_ALL_FAILED", "; ".join(problems))

    def _handle_status(self, route, exc):
        code = exc.status_code
        body = self._body(exc).lower()
        if code == 402 or (code in (403, 429) and any(w in body for w in CREDIT_WORDS)):
            self.dead.add(route.key)
            return f"[E_LLM_CREDITS] {route.model}: no credits left (HTTP {code})"
        if code == 429:
            self.cooldown[route.key] = time.time() + COOLDOWN_RATE
            return f"[E_LLM_RATE_LIMIT] {route.model}: rate limited, cooling down {COOLDOWN_RATE}s"
        if code == 404:
            self.dead.add(route.key)
            return f"[E_LLM_MODEL_UNAVAILABLE] {route.model}: not found on {route.label} provider"
        if code >= 500:
            self.cooldown[route.key] = time.time() + COOLDOWN_ERROR
            return f"[E_LLM_UPSTREAM] {route.model}: server error HTTP {code}"
        self.cooldown[route.key] = time.time() + COOLDOWN_RATE
        return f"[E_LLM_BAD_RESPONSE] {route.model}: HTTP {code}: {body[:200]}"

    @staticmethod
    def _body(exc):
        body = getattr(exc, "body", None)
        if isinstance(body, dict):
            inner = body.get("error", body)
            if isinstance(inner, dict) and inner.get("message"):
                return str(inner["message"])
        return str(exc)

    def json_call(self, system, user, max_tokens=1500):
        text_in = user
        for _ in range(2):
            raw = self.complete(system, text_in, max_tokens=max_tokens)
            try:
                return extract_json(raw)
            except ValueError:
                text_in = user + "\n\nYour previous reply was not valid JSON. Reply with only the JSON object."
        raise AgentError("E_LLM_BAD_RESPONSE", "the model did not return JSON twice in a row")

    def decide(self, user_text, image_b64):
        prompt_text = user_text
        for _ in range(2):
            parts = [
                {"type": "text", "text": prompt_text},
                {"type": "image_url",
                 "image_url": {"url": "data:image/png;base64," + image_b64}},
            ]
            raw = self.complete(STEP_PROMPT, parts, need_vision=True, max_tokens=800)
            try:
                return validate_decision(extract_json(raw))
            except ValueError as exc:
                prompt_text = (user_text + f"\n\nYour last reply was invalid: {exc}. "
                               "Return only the JSON object in the required format.")
        raise AgentError("E_LLM_BAD_RESPONSE", "the step decision was invalid twice in a row")