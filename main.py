from agent import AIAgent
from memory import init_db, add_task, list_tasks, mark_done

HELP = """
Commands:
  /add <title>            Add a task
  /add <title> | <notes>  Add a task with notes
  /list                  List open tasks
  /done <id>             Mark task done
  /today [minutes]       Make a simple plan for today (default 60)
  /next			 Show the next task to do
  /help                  Show commands
  exit                   Quit
Anything else = chat with the agent
"""

def try_natural_language_add(user_input: str):
    """
    Detect if the user is naturally asking to add a task and, if so,
    return (title, notes). Otherwise return None.
    """
    s = user_input.strip()

    triggers = [
        "add ",
        "add a task",
        "add task",
        "can you add",
        "put this on my todo",
        "put on my todo",
        "remind me to",
        "i need to",
        "i have to",
    ]

    lower = s.lower()
    if not any(lower.startswith(t) for t in triggers):
        return None

    # Remove common prefixes to get the actual task text
    prefixes = [
        "add a task to ",
        "add task to ",
        "add a task ",
        "add task ",
        "add ",
        "can you add a task to ",
        "can you add a task ",
        "can you add ",
        "put this on my todo ",
        "put on my todo ",
        "remind me to ",
        "i need to ",
        "i have to ",
    ]

    task_text = s
    for p in prefixes:
        if lower.startswith(p):
            task_text = s[len(p):].strip()
            break

    # Support optional notes via "|" like your /add command
    if "|" in task_text:
        title, notes = [x.strip() for x in task_text.split("|", 1)]
    else:
        title, notes = task_text, ""

    if not title:
        return None

    return title, notes

def main():
    init_db()
    agent = AIAgent(model="gpt-4.1-nano")

    print("Productivity Agent started. Type /help for commands.\n")

    while True:
        user_input = input("You: ").strip()
        if not user_input:
            continue
	
	# --- Natural language command aliases ---
        low = user_input.lower().strip()

        if low in ("list", "list tasks", "list the tasks", "show tasks", "show my tasks"):
            user_input = "/list"

        elif low in ("next", "next task", "what's next", "whats next"):
            user_input = "/next"

        elif low.startswith("today"):
            parts = low.split()
            if len(parts) == 1:
                user_input = "/today"
            else:
                user_input = "/today " + parts[1]

        # Natural language add-task (so you don’t always need /add)
        nl = try_natural_language_add(user_input)
        if nl:
            title, notes = nl
            task_id = add_task(title, notes)
            print(f"Agent: Added task #{task_id}: {title}\n")
            continue
        if user_input.lower() == "exit":
            print("Goodbye.")
            break

        if user_input.startswith("/help"):
            print(HELP)
            continue

        if user_input.startswith("/add "):
            raw = user_input[5:].strip()
            if "|" in raw:
                title, notes = [x.strip() for x in raw.split("|", 1)]
            else:
                title, notes = raw, ""
            task_id = add_task(title, notes)
            print(f"Agent: Added task #{task_id}: {title}\n")
            continue

        if user_input.startswith("/list"):
            tasks = list_tasks("open")
            if not tasks:
                print("Agent: No open tasks.\n")
            else:
                print("Agent: Open tasks:")
                for tid, title, notes in tasks[:20]:
                    extra = f" — {notes}" if notes else ""
                    print(f"  [{tid}] {title}{extra}")
                print()
            continue

        if user_input.startswith("/done "):
            try:
                tid = int(user_input[6:].strip())
            except ValueError:
                print("Agent: Usage: /done <id>\n")
                continue
            ok = mark_done(tid)
            print("Agent: Done.\n" if ok else "Agent: Could not mark done (check id).\n")
            continue

        if user_input.startswith("/next"):
            tasks = list_tasks("open")
            if not tasks:
                print("Agent: No open tasks. Add one with /add <title>\n")
                continue

            tid, title, notes = tasks[0]  # most recent open task
            extra = f" — {notes}" if notes else ""
            print(f"Agent: Next task → [{tid}] {title}{extra}")
            print(f"      When done: /done {tid}\n")
            continue

        if user_input.startswith("/today"):
            parts = user_input.split()
            minutes = 60
            if len(parts) >= 2:
                try:
                    minutes = int(parts[1])
                except ValueError:
                    print("Agent: Usage: /today [minutes]  (example: /today 90)\n")
                    continue

            tasks = list_tasks("open")
            if not tasks:
                prompt = f"I have {minutes} minutes today. Help me plan my day with 3 key actions."
            else:
                task_lines = []
                for tid, title, notes in tasks[:20]:
                    extra = f" — {notes}" if notes else ""
                    task_lines.append(f"[{tid}] {title}{extra}")
                task_text = "\n".join(task_lines)

                prompt = (
                    f"I have {minutes} minutes right now. "
                    f"Make me a simple plan for today using these open tasks.\n\n"
                    f"Open tasks:\n{task_text}\n\n"
                    "Output format (STRICT):\n"
		    "A) One-line goal for today\n"
		    "B) Time blocks that sum to the available minutes, like:\n"
		    "   - 0–10 min: ...\n"
		    "   - 10–40 min: ...\n"
		    "   - 40–60 min: ...\n"
		    "C) Which tasks to mark done (use ids), like: /done 3, /done 5\n"
		    "D) One fallback plan if I’m tired\n"
                )

            response = agent.respond(prompt)
            print("Agent:", response, "\n")
            continue

        response = agent.respond(user_input)
        print("Agent:", response, "\n")

if __name__ == "__main__":
    main()
