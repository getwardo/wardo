"""Google Drive, user side: offers to remember a new file outside the scope (dy:/dn: buttons) and import messages
(paused at the cap, done). The connector (connectors/gdrive) lists, downloads and indexes."""
from ..channels.base import Button, Click, Message, kb, notify
from ..connectors.base import Alert
from ..connectors.gdrive import client as gdrive
from ..i18n import t


def on_alert(a: Alert) -> None:
    d = a.data
    if a.kind == "new_files":  # more than 3 files in the same folder: one message for the batch
        notify(Message(t("🗂 {count} new files in your Drive, folder “{folder}”:\n{names}\nShall I remember them?",
                         count=d["count"], folder=d["folder"] or t("root"), names=d["names"]),
                       kb([(t("📥 Remember all"), f"dy:{d['first']}"), (t("🙈 Ignore"), f"dn:{d['first']}")])))
    elif a.kind == "new_file":
        notify(Message(t("🗂 New file in your Drive: “{path}”{size}. Shall I remember it?",
                         path=d["path"], size=d["size"]),
                       kb([(t("📥 Remember"), f"dy:{d['n']}"), (t("🙈 Ignore"), f"dn:{d['n']}")])))
    elif a.kind == "import_paused":
        notify(Message(t("⏸ Drive import paused: budget of {budget:g} $ reached, {left} file(s) left. "
                         "To continue: wardo drive-import --budget <amount> (see docs/INSTALL.md).",
                         budget=d["budget"], left=d["left"])))
    elif a.kind == "import_done":
        notify(Message(t("🗂 Drive import done: {ok} files remembered, {passages} passages, {err} error(s), "
                         "{cost:.2f} $. Files added or changed in these folders are followed; for a new file "
                         "elsewhere in the Drive, I will ask you.",
                         ok=d["ok"], passages=d["passages"], err=d["err"], cost=d["cost"])))


# --- commands and buttons (full list: features/commands.py; the channel routes) ----------------------------
def _file_button(click: Click, action: str, n: int) -> None:
    """dy: / dn:: remember or ignore a new Drive file (or a batch)."""
    k = gdrive.answer(n, action == "dy")
    label = (t("remembering it ({k} file(s), within 5 min)", k=k) if action == "dy" else t("ignored")) if k \
        else t("already handled")
    click.ack(label)
    click.close(label)


BUTTONS = (Button(("dy", "dn"), _file_button),)
