
import json
import subprocess
import time

import desktop_core

from llm import LLM


class Agent:
    def __init__(self):
        self.llm = LLM()
        self.max_steps = 60

    def execute(self, action):
        kind = action["type"]

        if kind == "move_mouse":
            desktop_core.move_mouse(
                int(action["x"]),
                int(action["y"])
            )
            return "Mouse movement executed"

        if kind == "click":
            desktop_core.move_mouse(
                int(action["x"]),
                int(action["y"])
            )
            desktop_core.click(
                action.get("button", "left"),
                int(action.get("clicks", 1))
            )
            return "Mouse click executed"

        if kind == "type":
            desktop_core.type_text(action["text"])
            return "Text entered"

        if kind == "hotkey":
            desktop_core.hotkey(action["keys"])
            return "Keyboard shortcut executed"

        if kind == "press_key":
            desktop_core.press_key(action["key"])
            return "Key pressed"

        if kind == "wait":
            seconds = min(max(float(action.get("seconds", 1)), 0), 30)
            time.sleep(seconds)
            return f"Waited {seconds} seconds"

        if kind == "run_command":
            result = subprocess.run(
                action["command"],
                shell=True,
                capture_output=True,
                text=True,
                timeout=120
            )

            return {
                "returncode": result.returncode,
                "stdout": result.stdout[-8000:],
                "stderr": result.stderr[-8000:]
            }

        if kind == "done":
            return action.get("message", "Completed")

        raise ValueError(f"Unknown action: {kind}")

    def run(self, objective):
        history = [
            {
                "role": "user",
                "content": f"User objective: {objective}"
            }
        ]

        print(f"\nObjective: {objective}")
        print(f"Platform: {desktop_core.platform_name()}")

        for step in range(1, self.max_steps + 1):
            print(f"\n[{step}/{self.max_steps}] Observing...")

            screenshot, width, height = desktop_core.capture()

            decision = self.llm.decide(
                history,
                screenshot,
                width,
                height
            )

            thought = decision.get("thought", "")
            action = decision["action"]

            if thought:
                print(f"Thinking: {thought}")

            print(f"Action: {action['type']}")

            if action["type"] == "done":
                print(f"\nCompleted: {action.get('message', '')}")
                return

            try:
                result = self.execute(action)
                success = True
            except Exception as error:
                result = str(error)
                success = False

            print(f"Result: {str(result)[:500]}")

            history.append({
                "role": "assistant",
                "content": json.dumps(decision, ensure_ascii=False)
            })

            history.append({
                "role": "user",
                "content": (
                    f"Execution success: {success}\n"
                    f"Execution result: {result}\n"
                    "Inspect the updated desktop and decide what to do next."
                )
            })

        print("Maximum execution steps reached.")
