import os
import re
from dotenv import load_dotenv

from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, ContextTypes, filters
from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import CallbackQueryHandler
from memory import reschedule_task


from agent import AIAgent
from memory import init_db, add_task, list_tasks, mark_done, done_today, progress_today, list_open_grouped, today_str, tomorrow_str

load_dotenv()

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")


# ---------- Helpers (natural language parsing) ----------

def parse_add(text: str):
    """
    Supports:
      add <title>
      add <title> | <notes>
      remind me to <title>
      i need to <title>
    Returns (title, notes) or None.
    """
    s = text.strip()
    low = s.lower()

    triggers = [
        "add ",
        "add a task",
        "add task",
        "remind me to",
        "i need to",
        "i have to",
        "put on my todo",
        "put this on my todo",
        "can you add",
    ]
    if not any(low.startswith(t) for t in triggers):
        return None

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
        if low.startswith(p):
            task_text = s[len(p):].strip()
            break

    if "|" in task_text:
        title, notes = [x.strip() for x in task_text.split("|", 1)]
    else:
        title, notes = task_text, ""

    if not title:
        return None
    return title, notes


def parse_done(text: str):
    """
    Supports:
      done 3
      /done 3
    """
    m = re.match(r"^\s*/?done\s+(\d+)\s*$", text.strip(), flags=re.IGNORECASE)
    if not m:
        return None
    return int(m.group(1))


def parse_today(text: str):
    """
    Supports:
      today
      today 90
      /today 60
    Returns minutes (int).
    """
    m = re.match(r"^\s*/?today(?:\s+(\d+))?\s*$", text.strip(), flags=re.IGNORECASE)
    if not m:
        return None
    if m.group(1):
        return int(m.group(1))
    return 60


def is_options(text: str) -> bool:
    low = text.strip().lower()
    return low in (
        "options", "show options", "show me options",
        "what can you do", "help", "menu",
        "what options do we have", "what options do we have for today"
    )


def is_productivity_intent(text: str) -> bool:
    low = text.lower()
    keywords = [
        "task", "tasks", "todo", "to-do", "list", "next",
        "today", "plan", "schedule",
        "summary", "summarise", "summarize", "progress", "stats",
        "done", "complete", "finish",
        "add", "remind", "left", "leftover"
    ]
    return any(k in low for k in keywords)

def extract_schedule_suffix(s: str):
    s = s.strip()
    low_s = s.lower()
    if low_s.endswith(" /tomorrow"):
        return s[:-10].strip(), tomorrow_str()
    if low_s.endswith(" /today"):
        return s[:-7].strip(), today_str()
    return s, None

def main_keyboard():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("📅 Today 60", callback_data="today_60"),
            InlineKeyboardButton("➡️ Next", callback_data="next"),
        ],
        [
            InlineKeyboardButton("📌 List", callback_data="list"),
            InlineKeyboardButton("📊 Summary", callback_data="summary"),
        ],
    ])

def progress_bar(done: int, total: int, width: int = 10) -> str:
    if total <= 0:
        return "░" * width
    filled = int(round((done / total) * width))
    filled = max(0, min(width, filled))
    return "█" * filled + "░" * (width - filled)

def is_list(text: str):
    return text.strip().lower() in ("/list", "list", "list tasks", "list the tasks", "show tasks", "show my tasks")


def is_next(text: str):
    return text.strip().lower() in ("/next", "next", "next task", "what's next", "whats next")


OPTIONS_TEXT = (
    "Here’s what I can do:\n\n"
    "➕ Add a task:\n"
    "  • add apply internships | submit 2 applications\n\n"
    "📌 List open tasks:\n"
    "  • list\n\n"
    "➡️ Next task:\n"
    "  • next\n\n"
    "📅 Plan time:\n"
    "  • today 60   (or today 90)\n\n"
    "✅ Mark done:\n"
    "  • done 3\n\n"
    "📊 Daily progress:\n"
    "  • summary\n"
)

# ---------- Bot handlers ----------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = (
        "✅ Productivity bot is live.\n\n"
        "Try:\n"
        "• add apply internships | submit 2 applications\n"
        "• list\n"
        "• next\n"
        "• today 90\n"
        "• done 3\n"
    )
    await update.message.reply_text(msg)


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = (
        "Commands:\n"
        "• add <title> | <notes>\n"
        "• list\n"
        "• next\n"
        "• today [minutes]\n"
        "• done <id>\n"
        "• /start\n"
        "• /help\n"
    )
    await update.message.reply_text(msg)


async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    data = query.data

    # 📌 LIST
    if data == "list":
        tasks = list_tasks("open")
        if not tasks:
            text = "✅ No open tasks."
        else:
            lines = ["📌 Open tasks:"]
            for tid, title, notes in tasks[:20]:
                extra = f" — {notes}" if notes else ""
                lines.append(f"[{tid}] {title}{extra}")
            text = "\n".join(lines)

    # ➡️ NEXT
    elif data == "next":
        tasks = list_tasks("open")
        if not tasks:
            text = "✅ No open tasks. Say: add <task>"
        else:
            tid, title, notes = tasks[0]
            extra = f" — {notes}" if notes else ""
            text = f"➡️ Next task:\n[{tid}] {title}{extra}\n\nWhen done: done {tid}"

    # 📅 TODAY
    elif data == "today_60":
        minutes = 60
        tasks = list_tasks("open")

        if not tasks:
            prompt = f"I have {minutes} minutes today. Help me plan with 3 key actions."
        else:
            task_lines = []
            for tid, title, notes in tasks[:20]:
                extra = f" — {notes}" if notes else ""
                task_lines.append(f"[{tid}] {title}{extra}")

            task_text = "\n".join(task_lines)
            prompt = (
                f"I have {minutes} minutes right now. Make a simple plan using these open tasks.\n\n"
                f"Open tasks:\n{task_text}\n\n"
                "Output format (STRICT):\n"
                "A) One-line goal for today\n"
                "B) Time blocks that sum to the available minutes\n"
                "C) Which tasks to mark done (use ids)\n"
                "D) One fallback plan if I’m tired\n"
            )

        agent: AIAgent = context.bot_data["agent"]
        text = agent.respond(prompt)

    # 📊 SUMMARY
    elif data == "summary":
        done_count, open_count, total = progress_today()
        percent = int((done_count / total) * 100) if total else 0

        done_list = done_today()
        open_list = list_tasks("open")

        lines = [
            "📊 Today’s Summary",
            f"Progress: {progress_bar(done_count, total)} {percent}%",
            f"Done: {done_count}   Left: {open_count}",
            "",
        ]

        if done_list:
            lines.append("✅ Done today:")
            for tid, title, notes in done_list[:8]:
                extra = f" — {notes}" if notes else ""
                lines.append(f"- [{tid}] {title}{extra}")
            lines.append("")

        if open_list:
            lines.append("📌 Left:")
            for tid, title, notes in open_list[:8]:
                extra = f" — {notes}" if notes else ""
                lines.append(f"- [{tid}] {title}{extra}")
            lines.append("")
            lines.append(f"Next: done {open_list[0][0]}")

        text = "\n".join(lines)

    else:
        text = "Unknown action."

    await query.message.reply_text(text, reply_markup=main_keyboard())


async def on_message(update: Update, context: ContextTypes.DEFAULT_TYPE):

    text = (update.message.text or "").strip()
    if not text:
        return

    # 0) Options / menu (hard-coded, no LLM)
    if is_options(text):
        await update.message.reply_text(OPTIONS_TEXT, reply_markup=main_keyboard())
        return

    low = text.strip().lower()

    # Date truth (no LLM)
    if low in ("date", "date?", "today date", "what's the date", "whats the date", "/date"):
        await update.message.reply_text(f"Today is {today_str()}", reply_markup=main_keyboard())
        return

    if low in ("tomorrow", "tomorrow?", "tomorrow date", "what's the date tomorrow", "whats the date tomorrow", "/tomorrow"):
        await update.message.reply_text(f"Tomorrow is {tomorrow_str()}", reply_markup=main_keyboard())
        return


    if (
        low in ("summary", "/summary", "progress", "stats")
        or "summaris" in low
        or ("what did" in low and "today" in low)
        or ("what we did" in low and "today" in low)
    ):
        done_list = done_today()
        carry_over, today_tasks, future = list_open_grouped()

        done_count = len(done_list)
        left_count = len(carry_over) + len(today_tasks)
        total = done_count + left_count
        percent = int((done_count / total) * 100) if total else 0

        lines = [
            "📊 Today’s Summary",
            f"Progress: {progress_bar(done_count, total)} {percent}%",
            f"✅ Done today: {done_count}",
            f"⏰ Carry-over: {len(carry_over)}",
            f"📌 Today: {len(today_tasks)}",
            "",
        ]

        if done_list:
            lines.append("✅ Done today:")
            for tid, title, notes, done_at in done_list[:8]:
                extra = f" — {notes}" if notes else ""
                lines.append(f"- [{tid}] {title}{extra}")
            lines.append("")

        if carry_over:
            lines.append("⏰ Carry-over (from earlier):")
            for tid, title, notes, sched in carry_over[:8]:
                extra = f" — {notes}" if notes else ""
                lines.append(f"- [{tid}] {title}{extra}")
            lines.append("")

        if today_tasks:
            lines.append("📌 Today:")
            for tid, title, notes, sched in today_tasks[:8]:
                extra = f" — {notes}" if notes else ""
                lines.append(f"- [{tid}] {title}{extra}")
            lines.append("")

        # next hint: carry-over first, else today
        if carry_over:
            lines.append(f"Next: done {carry_over[0][0]}")
        elif today_tasks:
            lines.append(f"Next: done {today_tasks[0][0]}")
        else:
            lines.append("No pending tasks. Add one with: add <task>")

        await update.message.reply_text("\n".join(lines), reply_markup=main_keyboard())
        return


    # 1) Add task (natural language)
    add_parsed = parse_add(text)
    if add_parsed:
        title, notes = add_parsed
        title, scheduled = extract_schedule_suffix(title)
        task_id = add_task(title, notes, scheduled_for=scheduled)
        await update.message.reply_text(f"✅ Added task #{task_id}: {title}")
        return

    # 2) List tasks
    if is_list(text):
        tasks = list_tasks("open")
        if not tasks:
            await update.message.reply_text("✅ No open tasks.")
            return
        lines = ["📌 Open tasks:"]
        for tid, title, notes in tasks[:20]:
            extra = f" — {notes}" if notes else ""
            lines.append(f"[{tid}] {title}{extra}")
        await update.message.reply_text("\n".join(lines))
        return

    # 3) Next task
    if is_next(text):
        carry_over, today_tasks, future = list_open_grouped()
        bucket = carry_over or today_tasks or future
        if not bucket:
            await update.message.reply_text("✅ No open tasks. Say: add <task>", reply_markup=main_keyboard())
            return

        tid, title, notes, sched = bucket[0]
        extra = f" — {notes}" if notes else ""
        prefix = "⏰ Carry-over" if bucket is carry_over else ("📌 Today" if bucket is today_tasks else "🔜 Future")
        await update.message.reply_text(
            f"{prefix} next:\n[{tid}] {title}{extra}\n\nWhen done: done {tid}",
            reply_markup=main_keyboard()
        )
        return

    # 4) Done
    done_id = parse_done(text)
    if done_id is not None:
        ok = mark_done(done_id)
        await update.message.reply_text("✅ Done." if ok else "❌ Could not mark done (check id).")
        return

    # 5) Today plan (LLM)
    minutes = parse_today(text)
    if minutes is not None:
        tasks = list_tasks("open")
        if not tasks:
            prompt = f"I have {minutes} minutes today. Help me plan with 3 key actions."
        else:
            task_lines = []
            for tid, title, notes in tasks[:20]:
                extra = f" — {notes}" if notes else ""
                task_lines.append(f"[{tid}] {title}{extra}")
            task_text = "\n".join(task_lines)
            prompt = (
                f"I have {minutes} minutes right now. Make a simple plan using these open tasks.\n\n"
                f"Open tasks:\n{task_text}\n\n"
                "Output format (STRICT):\n"
                "A) One-line goal for today\n"
                "B) Time blocks that sum to the available minutes, like:\n"
                "   - 0–10 min: ...\n"
                "   - 10–40 min: ...\n"
                "   - 40–60 min: ...\n"
                "C) Which tasks to mark done (use ids), like: done 3, done 5\n"
                "D) One fallback plan if I’m tired\n"
            )

        agent: AIAgent = context.bot_data["agent"]
        response = agent.respond(prompt)
        await update.message.reply_text(response)
        return

    if text.strip().lower() in ("summary", "/summary", "progress", "stats"):
        done_count, open_count, total = progress_today()
        percent = int((done_count / total) * 100) if total else 0

        done_list = done_today()
        open_list = list_tasks("open")

        lines = [
            "📊 Today’s Summary",
            f"Progress: {progress_bar(done_count, total)} {percent}%",
            f"Done: {done_count}   Left: {open_count}",
            "",
        ]

        if done_list:
            lines.append("✅ Done today:")
            for tid, title, notes in done_list[:8]:
                extra = f" — {notes}" if notes else ""
                lines.append(f"- [{tid}] {title}{extra}")
            lines.append("")

        if open_list:
            lines.append("📌 Left:")
            for tid, title, notes in open_list[:8]:
                extra = f" — {notes}" if notes else ""
                lines.append(f"- [{tid}] {title}{extra}")
            lines.append("")
            lines.append(f"Next: done {open_list[0][0]}")

        await update.message.reply_text(
            "\n".join(lines),
            reply_markup=main_keyboard()
        )
        return

    if low.startswith("move "):
        parts = text.split()
        if len(parts) < 2 or not parts[1].isdigit():
            await update.message.reply_text("Usage: move <id> /tomorrow  (or /today)", reply_markup=main_keyboard())
            return

        task_id = int(parts[1])
        when = parts[2].lower() if len(parts) >= 3 else "/tomorrow"

        if when in ("/tomorrow", "tomorrow"):
            target = tomorrow_str()
        elif when in ("/today", "today"):
            target = today_str()
        else:
            await update.message.reply_text("Use /today or /tomorrow.", reply_markup=main_keyboard())
            return

        ok = reschedule_task(task_id, target)
        if ok:
            await update.message.reply_text(f"✅ Moved task {task_id} to {target}", reply_markup=main_keyboard())
        else:
            await update.message.reply_text("⚠️ Couldn't move that task (check id / must be open).", reply_markup=main_keyboard())
        return

    # Productivity-first gate: if message looks like productivity but didn't match a handler,
    # don't let the LLM invent tasks. Redirect to real commands/menu.
    if is_productivity_intent(text):
        await update.message.reply_text(
            "I can help with tasks and planning. Try: list, next, today 60, add <task>, summary.",
            reply_markup=main_keyboard()
        )
        return


    # 6) Fallback: normal chat with your agent
    agent: AIAgent = context.bot_data["agent"]
    response = agent.respond(text)
    await update.message.reply_text(response)


def main():
    if not TOKEN:
        raise RuntimeError("Missing TELEGRAM_BOT_TOKEN in .env")

    init_db()

    app = Application.builder().token(TOKEN).build()

    # Attach your AI agent to bot_data so handlers can use it
    app.bot_data["agent"] = AIAgent(model="gpt-4.1-nano")

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CallbackQueryHandler(on_button))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_message))

    print("Telegram bot running (polling)...")
    app.run_polling(close_loop=False)


if __name__ == "__main__":
    main()
