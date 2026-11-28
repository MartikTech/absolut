
import base64
import json
import os

from openai import OpenAI


SYSTEM_PROMPT = """
You are an autonomous desktop agent.

Your objective is to understand what the user wants, investigate
the environment, plan your approach, execute actions and verify
the results.

Think independently. Do not follow a fixed workflow when another
approach is more appropriate.

You can:
- Observe the desktop through screenshots.
- Move the mouse.
- Click.
- Type text.
- Press keyboard shortcuts.
- Execute terminal commands.
- Wait for applications to respond.

Choose between graphical interaction and direct commands based
on efficiency, reliability and context.

You must:
- Understand the overall objective.
- Break complicated objectives into manageable steps.
- Reconsider your plan when new information appears.
- Observe the screen after every action.
- Verify that actions actually worked.
- Learn from failures and try different approaches.
- Avoid unnecessary LLM calls for simple operations.

Return exactly one action per response as valid JSON.

Available actions:

{"type":"move_mouse","x":500,"y":300}
{"type":"click","x":500,"y":300,"button":"left","clicks":1}
{"type":"type","text":"Hello"}
{"type":"hotkey","keys":["ctrl","l"]}
{"type":"press_key","key":"enter"}
{"type":"wait","seconds":2}
{"type":"run_command","command":"command"}
{"type":"done","message":"Task completed"}

Coordinates refer to the screenshot dimensions supplied to you.

Do not claim completion without evidence.
"""


class LLM:
    def __init__(self):
        self.client = OpenAI(
            api_key=os.environ["AI_API_KEY"],
            base_url=os.environ["AI_BASE_URL"],
            timeout=90
        )
        self.model = os.getenv("AI_MODEL", "gpt-4o-mini")

    def decide(self, history, screenshot, width, height):
        encoded = base64.b64encode(screenshot).decode("ascii")

        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            *history[-12:],
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": (
                            f"Current desktop screenshot: "
                            f"{width}x{height}. "
                            "Inspect the screen and decide the next action."
                        )
                    },
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:image/png;base64,{encoded}",
                            "detail": "high"
                        }
                    }
                ]
            }
        ]

        response = self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            response_format={"type": "json_object"},
            max_tokens=700
        )

        content = response.choices[0].message.content

        if not content:
            raise RuntimeError("Empty LLM response")

        decision = json.loads(content)

        if not isinstance(decision.get("action"), dict):
            raise ValueError("Invalid action returned by LLM")

        return decision
