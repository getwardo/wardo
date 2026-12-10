"""User-side tasks (todos): /tasks (one per message, ✅ button) and buttons ta: (task proposed by triage, added) /
td: (done)."""
from .. import db
from ..channels.base import Button, Click, Command, Message, kb, notify
from ..i18n import t


def _cmd_tasks(args: list[str]) -> None:
    with db.conn() as c:
        todos = db.todos.open_by_due(c)
    if not todos:
        notify(Message(t("No open tasks.")))
    for td in todos[:20]:
        notify(Message(f"☑️ {td['text']}" + (t(" (before {due:%d/%m})", due=td["due"]) if td["due"] else ""),
                       kb([(t("✅ Done"), f"td:{td['id']}")])))


def _status_button(click: Click, action: str, n: int) -> None:
    with db.conn() as c:
        db.todos.set_status(c, n, "open" if action == "ta" else "done")
    if action == "ta":
        click.ack(t("Task added"))
        click.close(t("task added"))
    else:
        click.ack(t("Done ✅"))
        click.close(t("done"))


COMMANDS = (Command(("/tasks", "/taches"), _cmd_tasks, lambda: t("Open tasks")),)
BUTTONS = (Button(("ta", "td"), _status_button),)
