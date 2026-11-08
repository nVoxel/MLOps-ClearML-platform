"""Review text normalization shared by data preparation, training and serving.

Standard library only, so the same code can be shipped to the serving
container next to the model without installing this package.
"""

import html
import re
import unicodedata

_URL = re.compile(r"https?://\S+|www\.\S+")
_HTML_TAG = re.compile(r"<[^>]+>")
_REPEATED_CHAR = re.compile(r"(.)\1{2,}")
_NOT_ALLOWED = re.compile(r"[^a-z0-9!?' ]+")
_SPACES = re.compile(r"\s+")


def clean_text(text: str | None) -> str:
    """Lowercase ASCII text with URLs, markup and punctuation noise removed.

    Keeps "!", "?" and apostrophes, which carry sentiment ("don't", "great!!").
    """
    if not text:
        return ""
    text = html.unescape(text)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = text.lower()
    text = _URL.sub(" ", text)
    text = _HTML_TAG.sub(" ", text)
    text = _REPEATED_CHAR.sub(r"\1\1", text)  # "soooo goooood" -> "soo good"
    text = _NOT_ALLOWED.sub(" ", text)
    return _SPACES.sub(" ", text).strip()


def review_text(title: str | None, body: str | None) -> str:
    """The model input: cleaned title and body joined into one string."""
    return clean_text(f"{title or ''}. {body or ''}")
