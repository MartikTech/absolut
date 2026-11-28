
from dotenv import load_dotenv

from agent import Agent


def main():
    load_dotenv()

    required = [
        "AI_API_KEY",
        "AI_BASE_URL",
        "AI_MODEL"
    ]

    import os

    missing = [key for key in required if not os.getenv(key)]

    if missing:
        raise RuntimeError(
            f"Missing environment variables: {', '.join(missing)}"
        )

    agent = Agent()

    print("\nDesktop Agent")
    print("Type exit to quit.\n")

    while True:
        try:
            objective = input("You > ").strip()

            if objective.lower() in ("exit", "quit"):
                break

            if objective:
                agent.run(objective)

        except KeyboardInterrupt:
            print("\nInterrupted.")

        except Exception as error:
            print(f"Error: {error}")


if __name__ == "__main__":
    main()
