"""Table `chat_log`: the conversation exchanges (role user/assistant, channel: telegram, voice_message, siri, voice)."""


def last(c, n: int = 10) -> list[dict]:
    """The last n exchanges, from the oldest to the latest."""
    return c.execute("SELECT * FROM chat_log ORDER BY id DESC LIMIT %s", (n,)).fetchall()[::-1]


def add(c, role: str, *, text: str, channel: str) -> None:
    c.execute("INSERT INTO chat_log(role, text, channel) VALUES (%s, %s, %s)", (role, text, channel))
