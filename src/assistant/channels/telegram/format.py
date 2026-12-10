"""Telegram formatting: the model's small Markdown -> Telegram HTML; buttons -> inline keyboard."""
import html
import re

from ..base import APP, LINK, Keyboard

_PRE = re.compile(r"```[a-z]*\n?(.*?)\n?```", re.S)
_LINK = re.compile(r"\[([^\]\n]+)\]\((https?://[^)\s]+)\)")
_CODE = re.compile(r"`([^`\n]+)`")
_BOLD = re.compile(r"\*\*(\S(?:[^*\n]*?\S)?)\*\*")
_TITLE = re.compile(r"^#{1,4}[ \t]+(.+?)[ \t]*#*[ \t]*$", re.M)
_BULLET = re.compile(r"^([ \t]*)[-*][ \t]+", re.M)


def to_html(text: str) -> str:
    """Small Markdown (**bold**, `code`, [link](url), # titles, - or * bullets, ```text``` block) -> Telegram HTML.
    Everything else is escaped: a "<" in an email subject stays text. A ``` block is rendered as is (no other
    formatting inside) as a code block: Telegram shows it with a Copy button (post drafts)."""
    blocks: list[str] = []

    def keep(m: re.Match) -> str:
        blocks.append(m[1])
        return f"\x00{len(blocks) - 1}\x00"

    out = _PRE.sub(keep, text)
    out = html.escape(out, quote=False)
    out = _LINK.sub(lambda m: f'<a href="{html.escape(html.unescape(m[2]))}">{m[1]}</a>', out)
    out = _CODE.sub(r"<code>\1</code>", out)
    out = _TITLE.sub(r"<b>\1</b>", out)
    out = _BULLET.sub(r"\1• ", out)
    out = _BOLD.sub(r"<b>\1</b>", out)
    return re.sub(r"\x00(\d+)\x00", lambda m: '<pre><code class="language-texte">'
                  f"{html.escape(blocks[int(m[1])], quote=False)}</code></pre>", out)


def keyboard(buttons: Keyboard | None) -> dict | None:
    """Buttons (channels.base.kb) -> reply_markup (None: no keyboard)."""
    if buttons is None:
        return None
    return {"inline_keyboard": [[_button(label, d) for label, d in row] for row in buttons]}


def _button(label: str, data: str) -> dict:
    if data.startswith(APP):
        return {"text": label, "web_app": {"url": data[len(APP):]}}
    if data.startswith(LINK):
        return {"text": label, "url": data[len(LINK):]}
    return {"text": label, "callback_data": data}
