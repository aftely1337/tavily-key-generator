import sys


_REPLACEMENTS = (
    ("\ufe0f", ""),
    ("✅", "[OK]"),
    ("❌", "[FAIL]"),
    ("⏳", "[WAIT]"),
    ("⚠️", "[WARN]"),
    ("⚠", "[WARN]"),
    ("📧", "[EMAIL]"),
    ("📨", "[MAIL]"),
    ("📬", "[MAILBOX]"),
    ("📮", "[MAILBOX]"),
    ("🌐", "[WEB]"),
    ("🧪", "[TEST]"),
    ("🎉", "[DONE]"),
    ("🔄", "[RETRY]"),
    ("⚙️", "[CFG]"),
    ("⚙", "[CFG]"),
    ("🧵", "[PAR]"),
    ("🚀", "[RUN]"),
    ("🔐", "[LOCK]"),
    ("🔍", "[SCAN]"),
    ("🔗", "[LINK]"),
    ("📝", "[FORM]"),
    ("📤", "[SEND]"),
    ("💡", "[TIP]"),
    ("🔑", "[KEY]"),
    ("🧭", "[NAV]"),
    ("📢", "[CHANNEL]"),
    ("💬", "[CHAT]"),
    ("📁", "[REPO]"),
    ("📙", "[INFO]"),
    ("📰", "[CHAT]"),
    ("📻", "[CHANNEL]"),
)


def _stream_encoding(file=None):
    stream = file or sys.stdout
    encoding = getattr(stream, "encoding", None)
    if encoding:
        return encoding

    stdout_encoding = getattr(sys.stdout, "encoding", None)
    if stdout_encoding:
        return stdout_encoding

    return "utf-8"


def _is_encodable(text: str, encoding: str) -> bool:
    try:
        text.encode(encoding)
    except UnicodeEncodeError:
        return False
    return True


def stream_supports_text(text, file=None) -> bool:
    return _is_encodable(str(text), _stream_encoding(file=file))


def stream_supports_unicode(file=None) -> bool:
    return stream_supports_text("📢✅┌─│", file=file)


def safe_text(text, file=None) -> str:
    text = str(text)
    encoding = _stream_encoding(file=file)
    if _is_encodable(text, encoding):
        return text

    downgraded = text
    for source, target in _REPLACEMENTS:
        downgraded = downgraded.replace(source, target)

    if _is_encodable(downgraded, encoding):
        return downgraded

    return downgraded.encode(encoding, errors="replace").decode(encoding)


def safe_print(*values, sep=" ", end="\n", file=None, flush=False):
    stream = file or sys.stdout
    text = sep.join(str(value) for value in values)
    stream.write(safe_text(text, file=stream))
    stream.write(safe_text(end, file=stream))
    if flush and hasattr(stream, "flush"):
        stream.flush()
