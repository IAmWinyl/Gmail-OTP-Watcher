"""Run the extractor over emails and report the codes it finds.

Usage: python tools/eval_emails.py <file.eml | folder> [...]
       python tools/eval_emails.py [--days 30]

Given files or folders of .eml files, prints the code each one yields. Without
them, checks real Gmail: the last N days of trash and archive plus the OTP
labels. That mail is cached in .eval_cache/, and each run is compared with the
previous one.
"""
import argparse
import base64
import email
import glob
import json
import os
import shutil
import sys
import time

from googleapiclient.discovery import build

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # project root
sys.path.insert(0, os.path.join(HERE, "src"))
import extract  # noqa: E402
import watcher  # noqa: E402

CACHE = os.path.join(HERE, ".eval_cache")
RAW = os.path.join(CACHE, "raw")
RESULTS = os.path.join(CACHE, "results.json")
PREV = os.path.join(CACHE, "results.prev.json")
LABELS = {"OTP": "otp", "OTP/False Positives": "false_positive"}


def list_ids(svc, **kwargs):
    ids, token = [], None
    while True:
        resp = svc.users().messages().list(
            userId="me", includeSpamTrash=True, maxResults=500,
            pageToken=token, **kwargs).execute(num_retries=7)
        ids += [m["id"] for m in resp.get("messages", [])]
        token = resp.get("nextPageToken")
        if not token:
            return ids


def raw_email(svc, mid):
    path = os.path.join(RAW, mid + ".eml")
    if not os.path.exists(path):
        # The per-minute quota is shared with the live watcher, so pace downloads.
        time.sleep(0.25)
        msg = svc.users().messages().get(
            userId="me", id=mid, format="raw").execute(num_retries=7)
        with open(path, "wb") as f:
            f.write(base64.urlsafe_b64decode(msg["raw"]))
    with open(path, "rb") as f:
        return f.read()


def context(bodies, found):
    """The blocks around the first block containing what was extracted."""
    for body in bodies:
        blocks = extract.to_blocks(body)
        for i, b in enumerate(blocks):
            if found in b:
                return " || ".join(x[:80] for x in blocks[max(0, i - 2):i + 2])
    return ""


def evaluate(days):
    os.makedirs(RAW, exist_ok=True)
    creds = watcher.get_credentials(os.path.join(HERE, "token.json"),
                                    os.path.join(HERE, "credentials.json"))
    svc = build("gmail", "v1", credentials=creds)

    tagged = {}
    labels = svc.users().labels().list(userId="me").execute(num_retries=7)["labels"]
    for lab in labels:
        if lab["name"] in LABELS:
            for mid in list_ids(svc, labelIds=[lab["id"]]):
                tagged.setdefault(mid, set()).add(LABELS[lab["name"]])
    window = f"newer_than:{days}d"
    ids = list_ids(svc, q=f"in:trash {window}")
    ids += list_ids(svc, q=f"-in:inbox -in:trash -in:spam -in:sent -in:drafts -in:chats {window}")
    ids = list(dict.fromkeys(ids + list(tagged)))

    results = []
    for n, mid in enumerate(ids, 1):
        if n % 50 == 0:
            print(f"  {n}/{len(ids)}")
        msg = email.message_from_bytes(raw_email(svc, mid))
        subject = extract.decode_hdr(msg["subject"])
        bodies = extract.get_bodies(msg)
        found = extract.extract_code(subject, bodies)
        results.append({
            "id": mid,
            "date": msg["date"],
            "from": extract.decode_hdr(msg["from"]),
            "subject": subject,
            "tags": sorted(tagged.get(mid, ())),
            "found": found,
            "context": context(bodies, found) if found else "",
        })
    return results


def show(r):
    tags = f" [{', '.join(r['tags'])}]" if r["tags"] else ""
    print(f"- {r['from']} | {r['subject']}{tags}\n    found: {r['found']!r}")
    if r["context"]:
        print(f"    near:  ...{r['context']}...")


def report(results, prev):
    hits = [r for r in results if r["found"]]
    print(f"\n{len(results)} emails, {len(hits)} with something extracted\n")

    print("== Extracted")
    for r in hits:
        show(r)
    print("\n== Labeled OTP but nothing extracted")
    for r in results:
        if "otp" in r["tags"] and "false_positive" not in r["tags"] and not r["found"]:
            show(r)
    print("\n== Labeled false positive but something extracted")
    for r in results:
        if "false_positive" in r["tags"] and r["found"]:
            show(r)

    if prev is not None:
        before = {r["id"]: r["found"] for r in prev}
        print("\n== Changed since last run")
        for r in results:
            if r["id"] in before and before[r["id"]] != r["found"]:
                print(f"- {r['from']} | {r['subject']}\n    was: {before[r['id']]!r}  now: {r['found']!r}")


def expand(args):
    """Files from the arguments: folders become their .eml files, and wildcards
    are expanded (Windows shells leave that to the program)."""
    paths = []
    for arg in args:
        if os.path.isdir(arg):
            paths += sorted(glob.glob(os.path.join(arg, "*.eml")))
        else:
            paths += sorted(glob.glob(arg)) or [arg]
    return paths


def check_file(path):
    with open(path, "rb") as f:
        msg = email.message_from_binary_file(f)
    return extract.extract_code(extract.decode_hdr(msg["subject"]), extract.get_bodies(msg))


def check_files(paths):
    for path in paths:
        try:
            code = check_file(path) or "no code"
        except OSError as e:
            code = f"can't read: {e.strerror}"
        print(code if len(paths) == 1 else f"{code:<10} {os.path.basename(path)}")


def check_gmail(days):
    prev = None
    if os.path.exists(RESULTS):
        shutil.copy(RESULTS, PREV)
        with open(PREV) as f:
            prev = json.load(f)
    results = evaluate(days)
    with open(RESULTS, "w") as f:
        json.dump(results, f, indent=1)
    report(results, prev)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Report the codes the extractor finds.")
    ap.add_argument("files", nargs="*", help=".eml files or folders of them; omit to check Gmail")
    ap.add_argument("--days", type=int, default=30, help="how far back to check Gmail")
    args = ap.parse_args()
    if args.files:
        check_files(expand(args.files))
    else:
        check_gmail(args.days)
