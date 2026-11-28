"""Every failure the agent reports carries a code from this catalogue."""

CATALOG = {
    "E_CONFIG_MISSING": ("Configuration is incomplete",
                         "Copy .env.example to .env and fill in the listed variables."),
    "E_CONFIG_INVALID": ("Configuration value is invalid",
                         "Fix the value named above in .env and restart."),
    "E_DESKTOP_MISSING": ("Desktop backend is not available",
                          "Build the Rust module: cd rust && maturin develop --release, then restart."),
    "E_DESKTOP_PERMISSION": ("The OS refused desktop input",
                             "Linux: add your user to the input group or set up uinput. "
                             "Wayland: approve the screen/input portal prompt if one appeared."),
    "E_DESKTOP_UNSUPPORTED": ("This desktop backend cannot do that action",
                              "Use a keyboard shortcut or a shell command instead."),
    "E_DESKTOP_FAILED": ("A desktop action failed",
                         "Check that the target window still has focus and that coordinates are visible."),
    "E_COMMAND_FAILED": ("A shell command exited with an error",
                         "Read the stderr excerpt, then try a different command or fix the cause."),
    "E_COMMAND_TIMEOUT": ("A shell command did not finish in time",
                          "It may be waiting for input. Use a non-interactive flag, or raise AGENT_COMMAND_TIMEOUT."),
    "E_COMMAND_BLOCKED": ("A shell command was refused",
                          "The command looked destructive and was not confirmed. Choose a safer alternative."),
    "E_LLM_CREDITS": ("A model provider reports no credits",
                      "The agent switched to the next model. Add credits or AI_FREE_MODELS to continue."),
    "E_LLM_RATE_LIMIT": ("A model provider is rate limiting",
                         "The model is cooling down and the agent is using another one. Free routes have low limits."),
    "E_LLM_MODEL_UNAVAILABLE": ("A model name was not found on its provider",
                                "Check the spelling of AI_MODEL or the free model name against the provider's list."),
    "E_LLM_UPSTREAM": ("A model provider had a server error",
                       "Temporary. The agent switched to another model for now."),
    "E_LLM_NO_VISION": ("No vision-capable model is available",
                        "Set AI_MODEL to a vision model, or add vision models to AI_FREE_MODELS."),
    "E_LLM_BAD_RESPONSE": ("A model returned output the agent could not use",
                           "The agent asks again with a correction."),
    "E_LLM_ALL_FAILED": ("Every configured model failed",
                         "See the per-model reasons. Check credits, network, AI_BASE_URL and model names."),
    "E_ACTION_INVALID": ("The model proposed a malformed action",
                         "The agent asks the model to correct it."),
    "E_TARGET_NOT_FOUND": ("The expected element is not visible",
                           "Look again, or open the window or page that should contain it."),
    "E_STEP_BLOCKED": ("The model reports it is blocked",
                       "The stage is paused so you can decide."),
    "E_STEP_EXHAUSTED": ("A step used all its actions without finishing",
                         "The stage is paused so you can decide."),
    "E_BUDGET_EXHAUSTED": ("The action budget for this task is used up",
                           "Raise AGENT_MAX_ACTIONS in .env if the task really needs more."),
    "E_PLAN_INVALID": ("The model returned an invalid plan",
                       "Ask again with a shorter objective, or rephrase it."),
    "E_UNKNOWN": ("Unexpected error",
                  "Run with AGENT_DEBUG=1 to see the traceback."),
}


class AgentError(Exception):
    def __init__(self, code, detail="", *, step=None, hint=None):
        if code not in CATALOG:
            detail = f"unknown error code {code!r}; {detail}"
            code = "E_UNKNOWN"
        self.code = code
        self.detail = str(detail)
        self.step = step
        self.title, default_hint = CATALOG[code]
        self.hint = hint or default_hint
        super().__init__(self.render())

    def render(self):
        lines = [f"[{self.code}] {self.title}"]
        if self.detail:
            lines.append(f"  what: {self.detail}")
        if self.step:
            lines.append(f"  step: {self.step}")
        lines.append(f"  next: {self.hint}")
        return "\n".join(lines)


def classify_desktop(exc, action):
    """Turn an arbitrary exception from the Rust layer into a precise AgentError."""
    text = str(exc)
    low = text.lower()
    if any(word in low for word in ("permission", "denied", "not allowed", "access")):
        code = "E_DESKTOP_PERMISSION"
    elif any(word in low for word in ("unsupported", "not supported", "not implemented")):
        code = "E_DESKTOP_UNSUPPORTED"
    else:
        code = "E_DESKTOP_FAILED"
    return AgentError(code, f"{action} failed: {text or type(exc).__name__}")