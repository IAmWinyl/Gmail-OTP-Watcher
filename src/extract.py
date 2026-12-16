"""Find the sign-in code in an email."""
import html as html_lib
import re
import unicodedata
from email.header import decode_header, make_header


def decode_hdr(value):
    """Decode an RFC2047-encoded header (e.g. =?UTF-8?B?...?=) to plain text."""
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except Exception:
        return value


# Links are full of digit runs (a Google alert's "rfn%3D127" read as "3D127").
_URL = re.compile(r"<?https?://\S+>?")


def to_blocks(text):
    """Visual blocks (non-empty lines), without links or invisible characters."""
    text = _URL.sub(" ", text or "")
    text = unicodedata.normalize("NFKC", text)
    text = "".join(ch for ch in text
                   if ch == "\n" or not unicodedata.category(ch).startswith("C"))
    return [b for b in (re.sub(r"\s+", " ", ln).strip() for ln in text.split("\n")) if b]


# No generic "code:", bare "log in" or past tense ("PIN Verified"): receipts and
# sign-in alerts print those beside numbers that aren't codes.
VERIFY_KW = re.compile(
    r"verif(?!ied)|passcode|one[\s-]?time|single[\s-]?use|\botp\b"
    r"|authenticat(?!ed)|\b2fa\b"
    r"|two[\s-]?(?:factor|step)|multi[\s-]?factor"
    r"|(?:sign[\s-]?in|log[\s-]?in|login)\s+code",
    re.IGNORECASE,
)

# 4-8 digits, or 4-8 capitals and digits with both (Steam's "6PVGY", not TYPEFIRE).
_CODE = r"(?:\d{4,8}|(?=[A-Z0-9]*[A-Z])(?=[A-Z0-9]*\d)[A-Z0-9]{4,8})"

CODE_BLOCK = re.compile(_CODE)

# Hyphens as boundaries, so it can't take a chunk of 111-4000445-0831426.
CODE_IN_TEXT = re.compile(rf"(?<![A-Za-z0-9-]){_CODE}(?![A-Za-z0-9-])")

# Lowercase or longer codes (Photopea's "0463127d77") only right after "code:" or "code is".
LABELED_CODE = re.compile(
    r"\bcode(?:\s+is)?\s*:?\s*((?=[A-Za-z0-9]*[A-Za-z])(?=[A-Za-z0-9]*\d)[A-Za-z0-9]{4,12})"
    r"(?![A-Za-z0-9-])",
    re.IGNORECASE,
)

_MONTHS = r"jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec"

# Security alerts print dates right beside verification wording; a year is never the code.
DATE_TIME = re.compile(
    rf"\b(?:{_MONTHS})[a-z]*\.?\s+\d{{1,2}}(?:st|nd|rd|th)?\s*,?\s*(?:\d{{4}})?"
    rf"|\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:{_MONTHS})[a-z]*\.?\s*,?\s*(?:\d{{4}})?"
    r"|\b\d{1,2}[:.]\d{2}(?::\d{2})?\s*(?:[ap]\.?m\.?)?"
    r"|\b\d{1,4}[/-]\d{1,2}[/-]\d{1,4}\b",
    re.IGNORECASE,
)

# Max blocks between a code and its verification wording.
KW_REACH = 2


def extract_code(subject, bodies):
    """The code in or near verification wording, or None. Plain and HTML bodies
    are checked separately, since their layouts differ."""
    subject_block = [" ".join(to_blocks(subject))] if subject else []

    best = None
    for body in bodies:
        blocks = subject_block + to_blocks(body)
        kw = [i for i, b in enumerate(blocks) if VERIFY_KW.search(b)]
        if not kw:
            continue
        for i, block in enumerate(blocks):
            dist = min(abs(i - k) for k in kw)
            if dist > KW_REACH:
                continue
            alone = CODE_BLOCK.fullmatch(block) is not None
            dates = [m.span() for m in DATE_TIME.finditer(block)]
            spans = [m.span() for m in CODE_IN_TEXT.finditer(block)]
            spans += [m.span(1) for m in LABELED_CODE.finditer(block)]
            for start, end in spans:
                if any(s < end and start < e for s, e in dates):
                    continue
                code = block[start:end]
                # Nearest wording, then alone on its line, then 6 digits, then earliest.
                score = (dist, 0 if alone else 1, 0 if len(code) == 6 else 1, i)
                if best is None or score < best[0]:
                    best = (score, code)
    return best[1] if best else None


# Tags that start a new visual block; the rest (strong, span, a) are inline.
_BLOCK_TAGS = (r"p|div|td|th|tr|li|ul|ol|table|tbody|thead|h[1-6]|br|hr"
               r"|center|blockquote|section|article|header|footer|title")


def html_to_text(raw):
    """HTML to plain text with one visual block per line."""
    raw = re.sub(r"<(script|style|head)\b.*?</\1\s*>", "\n", raw,
                 flags=re.DOTALL | re.IGNORECASE)
    raw = re.sub(r"<!--.*?-->", " ", raw, flags=re.DOTALL)
    raw = re.sub(rf"</?(?:{_BLOCK_TAGS})\b[^>]*>", "\n", raw, flags=re.IGNORECASE)
    raw = re.sub(r"<[^>]+>", " ", raw)
    return html_lib.unescape(raw)


def get_bodies(mime_msg):
    """Each non-empty text part as plain text, HTML converted one block per line."""
    bodies = []
    for part in mime_msg.walk():
        ctype = part.get_content_type()
        if ctype not in ("text/plain", "text/html"):
            continue
        payload = part.get_payload(decode=True)  # decode transfer-encoding
        if payload is None:
            continue
        charset = part.get_content_charset() or "utf-8"
        txt = payload.decode(charset, errors="replace")
        if ctype == "text/html":
            txt = html_to_text(txt)
        if txt.strip():
            bodies.append(txt)
    return bodies
