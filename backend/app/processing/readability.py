"""Recognise the accessibility and account controls of an empty release page."""
import re


_CONTROLS = re.compile(
    r"text size\s+a-\s+a\+\s+theme colou?r\s+color blind mode\s+night reading mode\s+back\s+"
    r"(?:last updated on:\s+[a-z]+\s+\d{1,2}\s+[a-z]+\s+\d{4}\s+)?"
    r"(?:total visitors\s+[\d,]+\s+)?reset password\s+you don['’]t have an account yet\?\s+"
    r"add a comment\s+thank you for your feedback", re.IGNORECASE)


def is_template_only(text: str | None) -> bool:
    return bool(text and _CONTROLS.fullmatch(text.strip()))
