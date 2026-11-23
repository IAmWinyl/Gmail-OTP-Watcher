"""Finding the sign-in code in an email: decode it, turn it into the visual
blocks a person would see, and pick the code that stands alone next to
verification wording."""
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


# Links aren't text anyone reads, and they're full of digit runs: a Google
# security alert's "rfn%3D127" once read as the code "3D127".
_URL = re.compile(r"<?https?://\S+>?")


def to_blocks(text):
    """Split text into its visual blocks (one per non-empty line), with
    whitespace collapsed, links removed, and invisible characters (zero-width
    joiners etc.) dropped so they can't stop a block from reading as a bare
    code."""
    text = _URL.sub(" ", text or "")
    text = unicodedata.normalize("NFKC", text)
    text = "".join(ch for ch in text
                   if ch == "\n" or not unicodedata.category(ch).startswith("C"))
    return [b for b in (re.sub(r"\s+", " ", ln).strip() for ln in text.split("\n")) if b]


# Words that only show up around sign-in codes. Generic labels like "code:",
# "confirmation code" or "authorization code" are deliberately absent: DMV
# appointments and card receipts print those right above their own numbers.
# A bare "log in" is absent too ("Log in to your account" is in every receipt).
# Past tense is absent as well: "PIN Verified" on a card receipt and
# "Authenticated Aug 24" on a sign-in alert report something already done,
# they never introduce a code to type.
VERIFY_KW = re.compile(
    r"verif(?!ied)|passcode|one[\s-]?time|single[\s-]?use|\botp\b"
    r"|authenticat(?!ed)|\b2fa\b"
    r"|two[\s-]?(?:factor|step)|multi[\s-]?factor"
    r"|(?:sign[\s-]?in|log[\s-]?in|login)\s+code",
    re.IGNORECASE,
)

# A code: 4-8 digits, or 4-8 uppercase letters/digits with at least one of each
# (Steam's "6PVGY"), so a shouty word like TYPEFIRE never qualifies.
_CODE = r"(?:\d{4,8}|(?=[A-Z0-9]*[A-Z])(?=[A-Z0-9]*\d)[A-Z0-9]{4,8})"

# A whole block that is nothing but a code.
CODE_BLOCK = re.compile(_CODE)

# The same code sitting inside a longer block. Hyphens count as boundaries from
# the inside, so this can't bite a 7-digit chunk out of an order number like
# 111-4000445-0831426.
CODE_IN_TEXT = re.compile(rf"(?<![A-Za-z0-9-]){_CODE}(?![A-Za-z0-9-])")

_MONTHS = r"jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec"

# Dates and clock times are mostly 4-digit runs, and security mail prints them
# right beside verification wording ("Time: Nov 23, 2026 5:57 PM UTC"). A year
# is never the code, so these spans are skipped.
DATE_TIME = re.compile(
    rf"\b(?:{_MONTHS})[a-z]*\.?\s+\d{{1,2}}(?:st|nd|rd|th)?\s*,?\s*(?:\d{{4}})?"
    rf"|\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:{_MONTHS})[a-z]*\.?\s*,?\s*(?:\d{{4}})?"
    r"|\b\d{1,2}[:.]\d{2}(?::\d{2})?\s*(?:[ap]\.?m\.?)?"
    r"|\b\d{1,4}[/-]\d{1,2}[/-]\d{1,4}\b",
    re.IGNORECASE,
)

# How many blocks a code may sit from its verification wording. Real ones are
# directly above or below it ("Your one-time passcode:" then the code).
KW_REACH = 2


def extract_code(subject, bodies):
    """Pull a verification code out of an email, or None.

    What makes a code a code is the verification wording beside it, so a code
    counts when it sits in, or within KW_REACH blocks of, a block carrying that
    wording. Plenty of senders give the code a block of its own ("Your
    one-time passcode:" then the digits), but plenty write it inline instead
    ("Your verification code is 666314"), so requiring a block of its own
    misses them. Receipts and appointment emails that print "Auth code: 015016"
    are turned away by VERIFY_KW, which has no generic "code:" term.

    Each body (plain and HTML) is checked separately, since a sender can put
    the code alone in one and mid-sentence in the other.
    """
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
            for m in CODE_IN_TEXT.finditer(block):
                if any(s < m.end() and m.start() < e for s, e in dates):
                    continue  # part of a date or a clock time
                code = m.group()
                # Closest wording wins, then a code on a line of its own, then
                # 6 digits (the common length), then position.
                score = (dist, 0 if alone else 1, 0 if len(code) == 6 else 1, i)
                if best is None or score < best[0]:
                    best = (score, code)
    return best[1] if best else None


# Tags that start a new visual block. Everything else (strong, span, a, ...)
# is inline, so a code wrapped in <strong> still reads as a block of its own.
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
    """Every non-empty text part of an email as plain text, HTML parts
    converted with one visual block per line.

    Blank parts are skipped: senders sometimes include an EMPTY text/plain part
    alongside the real HTML.
    """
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
