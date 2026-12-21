#!/usr/bin/env python3
"""Post a prepared issue, or a verification round, to the QA Tracker — the Notion steps and nothing else.

  qa_post.py post <dir> [--dry-run --schema <schema.json>]
  qa_post.py status <page url or id> "<status>" [--dry-run --schema <schema.json>]

post <dir> reads <dir>/notion.json:

  {"properties": {"Title": "...", "Description": "...", "Type": "Report Bug", "Environment": ["TestFlight Dev"],
                  "Reported By": ["<user id>"], ...},              # names and values as the QA Tracker's schema has them
   "body": [{"video": "evidence/01-x.mp4", "caption": "..."},       # paths relative to <dir>
            {"image": "evidence/02-x.png", "caption": "..."},
            {"file": "evidence/03-x.pdf", "caption": "..."},        # any other file: a log, a PDF, a document
            {"quote": "a copied message, email or log, verbatim"},
            {"text": "plain text, `code` in backticks"}],
   "round": {"parent": "<original page url or id>", "n": 2}}       # only for a failed verification round

and, in order: fetches the data source's schema and stops on a property or option name it does not list; uploads each
file (single part to 20 MiB, multi-part in 10 MiB parts above) and checks the uploaded byte count; creates the page in
the data source with the body (with "round": as a sub-item, through "Parent item 2"); with "round": sets the parent's
Status to "QA Issues (<n>)" and inserts "QA Issues (<n>): <link>" at the top of the parent's body, adding a divider
under it when the parent's first block is not already such a line; reads everything back and compares it with what was
sent; prints the page URL, its created time and the upload sizes. Exit 0 when every read-back matches, 1 otherwise.
A single value given for a multi_select, people or relation property is sent as a list of one.

When the read-back matches, post also writes <dir>/evidence/manifest.json — one entry per body file, in body order:
{"file", "bytes", "sha256", "page", "block"} — and names those files in <dir>/evidence/.gitignore, so the page holds them
and git does not.

status <page> "<status>" sets that page's Status, after the same schema check, and reads it back.

  qa_post.py fetch <dir> [--dry-run]
  qa_post.py manifest <dir> --page <page url or id> [--page …] [--dry-run]

fetch <dir> restores <dir>/evidence/ from its manifest: each entry missing locally, or whose sha256 differs, is read
from its block, downloaded, and written only when its byte count and sha256 match the manifest; any that does not is
refused and named. Exit 0 when every entry is present and matches, 1 otherwise.

manifest <dir> --page <page> writes the manifest for a post made without one: every file on the page (on each page, when
--page is given more than once, as when a round's files went up on another issue's page) is downloaded once,
and each file in <dir>/evidence/ whose bytes are identical to one of them (sha256 and byte count, whatever either is
named) is entered under its local name and named in .gitignore; every local file the page holds no identical copy of is
listed, and stays.

  qa_post.py preview <dir>

preview <dir> reads <dir>/notion.json as post does and prints it as Markdown, laid out as the issue will read: its
title; its properties in the standard's order, any others after them — a person by name, a property left empty not
shown, an unset Status as the tracker's default, a round as the original it is filed under; Description; Steps to
Reproduce; then the body in order — a text block as written, an image or video as its file name and caption, nothing
uploaded, a quote as quoted lines; and last, every link in it that points outside the tracker, each of which should
follow a copy of its content (another QA Tracker issue's link is not listed). With NOTION_TOKEN set it reads the tracker's schema and each person's name and writes nothing; without it, a
person shows by id.

  qa_post.py connector <dir> --schema <fetched data source>
  qa_post.py upload <file> --url <upload_url> --auth <authorization>
  qa_post.py verify <dir> --page <fetched page> [--parent <fetched original>]

Connector mode, for a session that can't reach api.notion.com (Claude's Free plan allows package managers only) or has
no token: the same draft, posted through the Notion connector. connector <dir> checks notion.json against the data
source as the connector's fetch returned it (the result's text saved whole), and writes <dir>/connector/create-pages.json
(the parent, properties and content the connector's create-pages takes) and plan.json: each text file to attach with
the connector's create-attachment, replacing its {{attach n}} marker; each other file, under its "Evidence n, <name>"
line; for a round, the original's Status and the line for the top of its body. upload sends one file to the upload URL
the connector's create-file-upload returned, and exits 3 when the session can't reach it, so the reporter adds that file
by hand, directly under its line. verify compares the page as the connector fetched it with the draft: each property,
each text and quote, every file directly under its line, and for a round the original's Status and top line.

--dry-run, for post and status, prints each request instead of sending it, reading the schema from --schema (a data
source object as GET /v1/data_sources/<id> returns it) and no token; for fetch and manifest it reads and compares as
usual and writes nothing. A live run uses the running developer's own Notion integration token, from the NOTION_TOKEN
environment variable; Notion records that integration as the creator of what it writes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import mimetypes
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

API = "https://api.notion.com/v1"
VERSION = "2026-03-11"
DATA_SOURCE = "0a35c2d3-3887-8317-90bf-076cbd7fbd82"
TOKEN_VAR = "NOTION_TOKEN"
PARENT_PROPERTY = "Parent item 2"
STACK_LABEL = "QA Issues ({n}): "
SINGLE_LIMIT = 20 * 1024 * 1024
PART = 10 * 1024 * 1024
TEXT_LIMIT = 2000


class Notion:
    def __init__(self, token: str | None, dry: bool):
        self.token, self.dry = token, dry

    def call(self, method: str, path: str, body: dict | None = None, *, data: bytes | None = None,
             content_type: str = "application/json") -> dict:
        if self.dry:
            shown = json.dumps(body, ensure_ascii=False, indent=1) if body is not None else f"<{len(data or b'')} bytes>"
            print(f"\n{method} {path}\n{shown}")
            return {}
        payload = data if data is not None else (json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(API + path, method=method, data=payload, headers={
            "Authorization": f"Bearer {self.token}", "Notion-Version": VERSION, "Content-Type": content_type})
        try:
            with urllib.request.urlopen(req, timeout=300) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as err:
            sys.exit(f"Notion answered {err.code} to {method} {path}: {err.read().decode('utf-8', 'replace')[:600]}")


def read_token() -> str:
    token = os.environ.get(TOKEN_VAR, "").strip()
    if not token:
        sys.exit(f"{TOKEN_VAR} is not set: a live run uses your own Notion integration token")
    return token


def page_id(ref: str) -> str:
    found = re.findall(r"[0-9a-fA-F]{32}|[0-9a-fA-F-]{36}", ref)
    if not found:
        sys.exit(f"not a page url or id: {ref}")
    return found[-1].replace("-", "")


# -- the schema check --------------------------------------------------------------------------------------------
def options(prop: dict) -> list[str] | None:
    kind = prop["type"]
    if kind == "status":
        return [o["name"] for o in prop["status"]["options"]]
    if kind in ("select", "multi_select"):
        return [o["name"] for o in prop[kind]["options"]]
    return None


def check(schema: dict, values: dict) -> None:
    props = schema["properties"]
    for name, value in values.items():
        if name not in props:
            sys.exit(f"the schema has no property {name!r}")
        allowed = options(props[name])
        if allowed is not None:
            for v in (value if isinstance(value, list) else [value]):
                if v not in allowed:
                    sys.exit(f"{name!r} has no option {v!r}; it lists {allowed}")


# -- building requests -------------------------------------------------------------------------------------------
def rich(text: str) -> list[dict]:
    """Plain text with `code` spans; each run cut to Notion's 2000-character limit."""
    out = []
    for i, part in enumerate(re.split(r"`([^`]*)`", text)):
        for k in range(0, len(part), TEXT_LIMIT):
            item = {"type": "text", "text": {"content": part[k:k + TEXT_LIMIT]}}
            if i % 2:
                item["annotations"] = {"code": True}
            out.append(item)
    return out


LISTS = ("multi_select", "people", "relation")


def listed(schema: dict, props: dict) -> dict:
    """A single value given for a property the schema types as a list, read as a list of one."""
    kind = lambda k: schema["properties"].get(k, {}).get("type")
    return {k: [v] if kind(k) in LISTS and not isinstance(v, list) else v for k, v in props.items()}


def value(prop: dict, v) -> dict:
    kind = prop["type"]
    if kind in ("title", "rich_text"):
        return {kind: rich(v)}
    if kind in ("select", "status"):
        return {kind: {"name": v}}
    if kind == "multi_select":
        return {kind: [{"name": x} for x in v]}
    if kind == "people":
        return {kind: [{"object": "user", "id": x} for x in v]}
    if kind == "relation":
        return {kind: [{"id": page_id(x)} for x in v]}
    sys.exit(f"property {prop['name']!r} is a {kind}, which this tool does not write")


def is_text(path: Path) -> bool:
    """A file of UTF-8 text, such as a .log, which has no registered type."""
    try:
        path.read_bytes()[:1 << 16].decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


FILE_KINDS = ("video", "image", "file")


def file_kind(item: dict) -> str | None:
    """The body item's file key, or None for text and quotes."""
    return next((k for k in FILE_KINDS if k in item), None)


def block_type(item: dict) -> str:
    """The Notion block a body item becomes: a PDF shows as one, any other file as a file block."""
    kind = file_kind(item)
    if kind == "file" and item["file"].lower().endswith(".pdf"):
        return "pdf"
    return kind or ("quote" if "quote" in item else "paragraph")


def upload(n: Notion, path: Path) -> tuple[str, int]:
    size = path.stat().st_size
    ctype = mimetypes.guess_type(path.name)[0] or ("text/plain" if is_text(path) else "application/octet-stream")
    parts = 1 if size <= SINGLE_LIMIT else math.ceil(size / PART)
    body = {"filename": path.name, "content_type": ctype}
    body.update({"mode": "single_part"} if parts == 1 else {"mode": "multi_part", "number_of_parts": parts})
    fid = n.call("POST", "/file_uploads", body).get("id", f"<upload of {path.name}>")
    with path.open("rb") as f:
        for p in range(1, parts + 1):
            chunk = f.read(size if parts == 1 else PART)
            boundary = uuid.uuid4().hex
            fields = b"" if parts == 1 else (f'--{boundary}\r\nContent-Disposition: form-data; name="part_number"'
                                              f'\r\n\r\n{p}\r\n').encode()
            data = fields + (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{path.name}"\r\n'
                             f'Content-Type: {ctype}\r\n\r\n').encode() + chunk + f"\r\n--{boundary}--\r\n".encode()
            sent = n.call("POST", f"/file_uploads/{fid}/send", data=data,
                          content_type=f"multipart/form-data; boundary={boundary}")
    if parts > 1:
        sent = n.call("POST", f"/file_uploads/{fid}/complete", {})
    if not n.dry and (sent.get("status") != "uploaded" or sent.get("content_length") not in (None, size)):
        sys.exit(f"{path.name}: upload answered status {sent.get('status')!r}, "
                 f"{sent.get('content_length')} bytes against {size}")
    print(f"uploaded {path.name}: {size} bytes" + ("" if parts == 1 else f" in {parts} parts"))
    return fid, size


def blocks(n: Notion, d: Path, body: list[dict]) -> tuple[list[dict], list[tuple[str, int]]]:
    out, sizes = [], []
    for item in body:
        kind, btype = file_kind(item), block_type(item)
        if kind is None:
            text = item["quote"] if btype == "quote" else item["text"]
            out.append({"type": btype, btype: {"rich_text": rich(text)}})
            continue
        fid, size = upload(n, d / item[kind])
        sizes.append((item[kind], size))
        out.append({"type": btype, btype: {"type": "file_upload", "file_upload": {"id": fid},
                                           "caption": rich(item.get("caption", ""))}})
    return out, sizes


# -- reading back ------------------------------------------------------------------------------------------------
def plain(v: dict) -> object:
    kind = v["type"]
    x = v[kind]
    if kind in ("title", "rich_text"):
        return "".join(r["plain_text"] for r in x)
    if kind in ("select", "status"):
        return x and x["name"]
    if kind == "multi_select":
        return sorted(o["name"] for o in x)
    if kind == "people":
        return sorted(u["id"].replace("-", "") for u in x)
    if kind == "relation":
        return sorted(r["id"].replace("-", "") for r in x)
    return x


def compare(page: dict, sent: dict, schema: dict) -> bool:
    ok = True
    for name, v in sent.items():
        kind = schema["properties"][name]["type"]
        want = (sorted(x.replace("-", "") for x in v) if kind == "people" else
                sorted(page_id(x) for x in v) if kind == "relation" else
                sorted(v) if kind == "multi_select" else v)
        got = plain(page["properties"][name])
        if got != want:
            print(f"MISMATCH {name}: sent {want!r}, read back {got!r}")
            ok = False
    return ok


# -- the two commands --------------------------------------------------------------------------------------------
def post(n: Notion, schema: dict, d: Path) -> int:
    spec = json.loads((d / "notion.json").read_text())
    props = listed(schema, dict(spec["properties"]))
    rnd = spec.get("round")
    if rnd:
        props[PARENT_PROPERTY] = [rnd["parent"]]
        check(schema, {"Status": f"QA Issues ({rnd['n']})"})
    check(schema, props)
    children, sizes = blocks(n, d, spec.get("body", []))
    created = n.call("POST", "/pages", {
        "parent": {"type": "data_source_id", "data_source_id": DATA_SOURCE},
        "properties": {k: value(schema["properties"][k], v) for k, v in props.items()},
        "children": children})
    pid = created.get("id", "<new page>")
    if rnd:
        parent = page_id(rnd["parent"])
        n.call("PATCH", f"/pages/{parent}",
               {"properties": {"Status": {"status": {"name": f"QA Issues ({rnd['n']})"}}}})
        first = n.call("GET", f"/blocks/{parent}/children?page_size=1").get("results", [])
        stacked = bool(first) and first[0]["type"] == "paragraph" and "".join(
            r.get("plain_text", "") for r in first[0]["paragraph"]["rich_text"]).startswith("QA Issues (")
        line = {"type": "paragraph", "paragraph": {"rich_text": [
            {"type": "text", "text": {"content": STACK_LABEL.format(n=rnd["n"])}},
            {"type": "mention", "mention": {"type": "page", "page": {"id": pid}}}]}}
        n.call("PATCH", f"/blocks/{parent}/children",
               {"children": [line] if stacked else [line, {"type": "divider", "divider": {}}],
                "position": {"type": "start"}})
    if n.dry:
        return 0
    ok = compare(n.call("GET", f"/pages/{pid}"), props, schema)
    body = n.call("GET", f"/blocks/{pid}/children").get("results", [])
    if [b["type"] for b in body] != [b["type"] for b in children]:
        print(f"MISMATCH body: sent {[b['type'] for b in children]}, read back {[b['type'] for b in body]}")
        ok = False
    if rnd:
        status = plain(n.call("GET", f"/pages/{parent}")["properties"]["Status"])
        top = n.call("GET", f"/blocks/{parent}/children?page_size=1")["results"][0]
        mention = [r for r in top.get("paragraph", {}).get("rich_text", []) if r["type"] == "mention"]
        if status != f"QA Issues ({rnd['n']})" or not mention or \
                mention[0]["mention"]["page"]["id"].replace("-", "") != pid.replace("-", ""):
            print(f"MISMATCH parent: Status {status!r}, top block {top['type']}")
            ok = False
    print(f"page {created['url']}\ncreated {created['created_time']}")
    for name, size in sizes:
        print(f"upload {name}: {size} bytes")
    print("read back: " + ("matches" if ok else "DIFFERS"))
    if ok:
        files = [item[file_kind(item)] for item in spec.get("body", []) if file_kind(item)]
        held = [b for b in body if b["type"] in MEDIA]
        write_manifest(d, [entry(d / f, created["url"], b["id"]) for f, b in zip(files, held)], False)
    return 0 if ok else 1


def status(n: Notion, schema: dict, ref: str, name: str) -> int:
    check(schema, {"Status": name})
    pid = page_id(ref)
    n.call("PATCH", f"/pages/{pid}", {"properties": {"Status": {"status": {"name": name}}}})
    if n.dry:
        return 0
    got = plain(n.call("GET", f"/pages/{pid}")["properties"]["Status"])
    print(f"Status read back: {got!r}")
    return 0 if got == name else 1


# -- the evidence the page holds ---------------------------------------------------------------------------------
MEDIA = ("image", "video", "file", "pdf", "audio")
MANIFEST = "manifest.json"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def entry(path: Path, page: str, block: str) -> dict:
    return {"file": path.name, "bytes": path.stat().st_size, "sha256": sha256(path), "page": page, "block": block}


def write_manifest(d: Path, entries: list[dict], dry: bool) -> None:
    ev = d / "evidence"
    if not entries:
        print("no file held by the page: no manifest")
        return
    if dry:
        print(f"would write {ev / MANIFEST}: {len(entries)} entries")
        return
    (ev / MANIFEST).write_text(json.dumps(entries, indent=1, ensure_ascii=False) + "\n")
    ignore = ev / ".gitignore"
    lines = ignore.read_text().splitlines() if ignore.exists() else []
    lines += [e["file"] for e in entries if e["file"] not in lines]
    ignore.write_text("\n".join(lines) + "\n")
    print(f"manifest {ev / MANIFEST}: {len(entries)} files, named in {ignore}")


def held_url(n: Notion, block: str) -> tuple[str, str]:
    """The block's file: its current download URL and its file name."""
    b = n.call("GET", f"/blocks/{block}")
    f = b[b["type"]]
    url = f[f["type"]]["url"]
    return url, urllib.parse.unquote(urllib.parse.urlsplit(url).path.rsplit("/", 1)[-1])


def download(url: str, to: Path) -> tuple[int, str]:
    h, size = hashlib.sha256(), 0
    with urllib.request.urlopen(url, timeout=600) as resp, to.open("wb") as out:
        for chunk in iter(lambda: resp.read(1 << 20), b""):
            h.update(chunk); size += len(chunk); out.write(chunk)
    return size, h.hexdigest()


def fetch(n: Notion, d: Path, dry: bool) -> int:
    ev = d / "evidence"
    ok = True
    for e in json.loads((ev / MANIFEST).read_text()):
        local = ev / e["file"]
        if local.exists() and local.stat().st_size == e["bytes"] and sha256(local) == e["sha256"]:
            print(f"present {e['file']}")
            continue
        url, _ = held_url(n, e["block"])
        part = ev / (e["file"] + ".part")
        size, digest = download(url, part)
        if size != e["bytes"] or digest != e["sha256"]:
            part.unlink()
            print(f"REFUSED {e['file']}: {size} bytes, sha256 {digest[:16]}… against {e['bytes']}, {e['sha256'][:16]}…")
            ok = False
        elif dry:
            part.unlink()
            print(f"would restore {e['file']}: {size} bytes, matches")
        else:
            part.replace(local)
            print(f"restored {e['file']}: {size} bytes, matches")
    return 0 if ok else 1


HELD: dict[str, tuple[int, str, str]] = {}                   # block -> (bytes, sha256, the page's name), per run


def page_files(n: Notion, ref: str, scratch: Path) -> tuple[str, list[str]]:
    """A page's URL and its file blocks, each downloaded and hashed once per run."""
    pid = page_id(ref)
    page = n.call("GET", f"/pages/{pid}")["url"]
    ids, cursor = [], None
    while True:
        res = n.call("GET", f"/blocks/{pid}/children?page_size=100" + (f"&start_cursor={cursor}" if cursor else ""))
        ids += [b["id"] for b in res.get("results", []) if b["type"] in MEDIA]
        if not res.get("has_more"):
            break
        cursor = res["next_cursor"]
    for b in ids:
        if b not in HELD:
            url, name = held_url(n, b)
            size, digest = download(url, scratch)
            scratch.unlink()
            HELD[b] = (size, digest, name)
    return page, ids


def manifest(n: Notion, d: Path, refs: list[str], dry: bool) -> int:
    ev = d / "evidence"
    on_page: dict[tuple[int, str], tuple[str, str, str]] = {}   # (bytes, sha256) -> (page, block, the page's name)
    for ref in refs:
        try:
            page, ids = page_files(n, ref, ev / ".page-copy.part")
        except SystemExit as unreadable:                      # an archived or unshared page holds nothing we can read
            print(f"UNREADABLE page {ref}: {unreadable}")
            continue
        for b in ids:
            size, digest, name = HELD[b]
            on_page.setdefault((size, digest), (page, b, name))
    entries, left = [], []
    for local in sorted(p for p in ev.iterdir() if p.is_file() and p.name not in (".gitignore", MANIFEST)):
        found = on_page.get((local.stat().st_size, sha256(local)))
        if found:
            entries.append(entry(local, found[0], found[1]))
            print(f"held {local.name}: {local.stat().st_size} bytes, identical to {found[2]} on {found[0]}")
        else:
            left.append(local.name)
            print(f"LEFT {local.name}: the page holds no identical copy")
    write_manifest(d, entries, dry)
    print(f"{len(entries)} held by the page, {len(left)} left to commit")
    return 0


# -- the preview -------------------------------------------------------------------------------------------------
ORDER = ("Type", "Priority", "Client (Implementation)", "Environment", "Target", "Reported By", "Person")
TITLE, SECTIONS = "Title", ("Description", "Steps to Reproduce")


def cell(v) -> str:
    text = ", ".join(v) if isinstance(v, list) else str(v)
    return text.replace("|", "\\|").replace("\n", " ")


def names(props: dict) -> dict:
    """Each person's name by their id, read with NOTION_TOKEN; none without it, and an id it cannot read stays an id."""
    token = os.environ.get(TOKEN_VAR, "").strip()
    if not token:
        return {}
    n, found = Notion(token, False), {}
    try:
        schema = n.call("GET", f"/data_sources/{DATA_SOURCE}")
    except (SystemExit, OSError):                            # a refused or unreachable token: the ids stay
        return {}
    for k, v in props.items():
        if schema.get("properties", {}).get(k, {}).get("type") == "people":
            for uid in (v if isinstance(v, list) else [v]):
                try:
                    found[uid] = n.call("GET", f"/users/{uid}").get("name") or uid
                except (SystemExit, OSError):
                    found[uid] = uid
    return found


LINK = re.compile(r"\b[a-zA-Z][\w+.-]*://[^\s<>()\[\]\"']+|\b(?:[\w-]+\.)+[a-z]{2,}/[^\s<>()\[\]\"']+")
NOTION = re.compile(r"^(?:https?://)?(?:[\w-]+\.)*notion\.(?:so|com|site)(?:/|$)|^collection://", re.I)


def outside_links(texts: list[str]) -> list[str]:
    """Every link that does not point into Notion, in order of first appearance."""
    found = []
    for t in texts:
        for u in LINK.findall(t):
            u = u.rstrip(".,;:")
            if not NOTION.match(u) and u not in found:
                found.append(u)
    return found


def preview(d: Path) -> int:
    spec = json.loads((d / "notion.json").read_text())
    props = {k: v for k, v in spec["properties"].items() if v not in (None, "", [])}
    who = names(props)
    out = [f"# {props.get(TITLE) or '(untitled)'}"]
    rest = [k for k in props if k not in ORDER and k != TITLE and k not in SECTIONS]
    def shown(v):
        return cell([who.get(x, x) for x in v] if isinstance(v, list) else who.get(v, v) if isinstance(v, str) else v)
    rows = [f"| {k} | {shown(props[k])} |"
            for k in [k for k in ORDER if k in props] + rest]
    if "Status" not in props:
        rows.append("| Status | the tracker's default |")
    rnd = spec.get("round")
    if rnd:
        original = f"QA Issues ({rnd['n']}) of {rnd['parent']}"
        rows.append(f"| Round | {cell(original)} |")
    out.append("\n".join(["| Property | Value |", "|---|---|"] + rows))
    out += [f"## {k}\n\n{props[k]}" for k in SECTIONS if k in props]
    body = spec.get("body", [])
    if body:
        out.append("## Body")
    for item in body:
        kind = file_kind(item)
        if kind is None:
            out.append("\n".join("> " + line for line in item["quote"].split("\n")) if "quote" in item else item["text"])
            continue
        caption = item.get("caption", "")
        out.append(f"**{kind.capitalize()}:** `{Path(item[kind]).name}`" + (f" — {caption}" if caption else ""))
    texts = [str(v) for v in props.values()] + [item.get(k, "") for item in body for k in ("text", "quote", "caption")]
    links = outside_links(texts)
    if links:
        out.append("## Links outside the tracker\n\nEach should follow a copy of its content in this issue:\n\n"
                   + "\n".join(f"- {u}" for u in links))
    print("\n\n".join(out))
    return 0


# -- connector mode: the same draft, posted through the Notion connector -----------------------------------------
# For a session that cannot reach api.notion.com (Claude's Free plan allows package managers only) or has no token.
# `connector` checks the draft against the schema the connector fetched and writes, in <dir>/connector/, exactly what
# the connector's tools take; `verify` compares the page the connector fetched back with the draft.
CONNECTOR = "connector"
TEXT_EXT = {".txt": ".txt", ".log": ".txt", ".md": ".md", ".csv": ".csv", ".tsv": ".tsv", ".json": ".json",
            ".xml": ".xml", ".yaml": ".yaml", ".yml": ".yaml", ".html": ".html", ".svg": ".svg", ".css": ".css"}
TEXT_ATTACH_LIMIT = 200 * 1024
CONNECTOR_TYPES = {"text": "rich_text", "person": "people"}
ATTACH = "{{attach %d}}"
ADD_LABEL = "Evidence %d, %s"                                 # the caption line a manually added file sits under


def connector_schema(raw: str) -> dict:
    """The schema the Notion connector's fetch of the data source shows, as the REST form `check` reads.

    Takes the fetch result's text whole, or just its <data-source-state> JSON."""
    found = re.search(r"<data-source-state>\s*(\{.*?\})\s*</data-source-state>", raw, re.S)
    state = json.loads(found.group(1) if found else raw)
    props = {}
    for name, p in state.get("schema", state).items():
        kind = CONNECTOR_TYPES.get(p["type"], p["type"])
        entry = {"name": name, "type": kind}
        if kind == "status":
            opts = [o for group in p.get("groups", {}).values() for o in group] or p.get("options", [])
            entry["status"] = {"options": [{"name": o["name"]} for o in opts]}
        elif kind in ("select", "multi_select"):
            entry[kind] = {"options": [{"name": o["name"]} for o in p.get("options", [])]}
        props[name] = entry
    return {"properties": props}


def sqlite_value(kind: str, v):
    """A draft value in the form the connector's create-pages and update-page take."""
    if kind == "people":
        return [f"user://{x.replace('user://', '')}" for x in v]
    if kind == "relation":
        return [f"https://www.notion.so/{page_id(x)}" for x in v]
    return v


def md_text(text: str) -> str:
    """Plain draft text as Notion-flavored Markdown: tags escaped, each line break kept as a hard break."""
    return "\\\n".join(re.sub(r"<", r"\\<", line) for line in text.split("\n"))


def text_attachable(path: Path) -> str | None:
    """The filename the connector can attach this file under as text, or None when it can't take it as text."""
    ext = TEXT_EXT.get(path.suffix.lower())
    if not ext or path.stat().st_size > TEXT_ATTACH_LIMIT or not is_text(path):
        return None
    return path.stem + ext


def connector(d: Path, schema_file: Path) -> int:
    spec = json.loads((d / "notion.json").read_text())
    schema = connector_schema(schema_file.read_text())
    props = listed(schema, dict(spec["properties"]))
    rnd = spec.get("round")
    if rnd:
        props[PARENT_PROPERTY] = [rnd["parent"]]
        check(schema, {"Status": f"QA Issues ({rnd['n']})"})
    check(schema, props)
    out_dir = d / CONNECTOR
    out_dir.mkdir(exist_ok=True)
    values = {k: sqlite_value(schema["properties"][k]["type"], v) for k, v in props.items()}
    lines, attach, manual, n_files = [], [], [], 0
    for item in spec.get("body", []):
        kind = file_kind(item)
        if kind is None:
            lines.append(f"<quote>{md_text(item['quote'])}</quote>" if "quote" in item else md_text(item["text"]))
            continue
        n_files += 1
        path, caption = d / item[kind], item.get("caption", "")
        name = text_attachable(path)
        if name:
            k = len(attach) + 1
            attach.append({"marker": ATTACH % k, "filename": name, "content_file": str(path), "caption": caption})
            lines.append(ATTACH % k)
        else:
            label = ADD_LABEL % (n_files, path.name) + (f": {caption}" if caption else "")
            manual.append({"label": label, "file": str(path), "bytes": path.stat().st_size})
            lines.append(md_text(label))
    content = "\n\n".join(lines)
    page = {"parent": {"data_source_id": DATA_SOURCE}, "properties": values, "content": content}
    (out_dir / "create-pages.json").write_text(json.dumps(page, indent=1, ensure_ascii=False) + "\n")
    plan = {"attach": attach, "manual": manual, "round": rnd and {
        "parent": rnd["parent"], "status": f"QA Issues ({rnd['n']})", "line": STACK_LABEL.format(n=rnd["n"])}}
    (out_dir / "plan.json").write_text(json.dumps(plan, indent=1, ensure_ascii=False) + "\n")
    print(f"checked against the tracker's schema: {len(props)} properties")
    print(f"wrote {out_dir / 'create-pages.json'} and {out_dir / 'plan.json'}")
    for a in attach:
        print(f"attach as text: {a['content_file']} as {a['filename']}, replacing {a['marker']}")
    for m in manual:
        print(f"for the reporter to add under \"{m['label']}\": {m['file']} ({m['bytes']} bytes)")
    if rnd:
        print(f"round: then set {rnd['parent']} Status to {plan['round']['status']!r} and add the stack line")
    return 0


def fetched(raw: str) -> tuple[dict, str]:
    """A page as the connector's fetch returns it (its whole text, or the JSON around it): properties and content."""
    try:
        raw = json.loads(raw).get("text", raw)
    except (ValueError, AttributeError):
        pass
    props = re.search(r"<properties>\s*(\{.*?\})\s*</properties>", raw, re.S)
    content = re.search(r"<content>\s*(.*?)\s*</content>", raw, re.S)
    if not props:
        sys.exit("no <properties> in the fetched page: save the connector's fetch result whole")
    return json.loads(props.group(1)), content.group(1) if content else ""


def norm(kind: str, v) -> object:
    if kind in ("people", "relation"):
        return sorted(re.sub(r"^user://|^https?://\S*/(?:p/)?", "", str(x)).replace("-", "").split("?")[0][-32:]
                      if kind == "relation" else str(x).replace("user://", "").replace("-", "") for x in v)
    if kind == "multi_select":
        return sorted(v)
    if isinstance(v, str):
        v = re.sub(r"</?code>", "`", v.replace("<br />", "\n").replace("<br>", "\n"))
        v = re.sub(r"^> ?", "", v, flags=re.M)                # a quote as the fetch shows it
        return re.sub(r"\\([\\`*_<>\[\]~-])", r"\1", v).strip()
    return v


MEDIA_TAG = re.compile(r"<(image|video|file|pdf|audio)\b[^>]*source=\"[^\"]+\"|!\[[^\]]*\]\([^)]+\)")


def verify(d: Path, page_file: Path, parent_file: Path | None = None) -> int:
    spec = json.loads((d / "notion.json").read_text())
    page = json.loads((d / CONNECTOR / "create-pages.json").read_text())
    plan = json.loads((d / CONNECTOR / "plan.json").read_text())
    got, content = fetched(page_file.read_text())
    ok = True
    for name, want in page["properties"].items():
        kind = "people" if isinstance(want, list) and all(str(x).startswith("user://") for x in want) else \
            "relation" if name == PARENT_PROPERTY else "multi_select" if isinstance(want, list) else "text"
        if norm(kind, got.get(name)) != norm(kind, want):
            print(f"MISMATCH {name}: sent {want!r}, read back {got.get(name)!r}")
            ok = False
    text = norm("text", content)
    for item in spec.get("body", []):
        for k in ("text", "quote"):
            if k in item and norm("text", item[k]) not in text:
                print(f"MISSING {k}: {item[k][:60]!r}")
                ok = False
    if "{{attach" in content:
        print("MISSING a text attachment: a {{attach n}} marker is still on the page")
        ok = False
    blocks = [b.strip() for b in re.split(r"\n\s*\n", content) if b.strip()]
    for m in plan["manual"]:
        at = next((i for i, b in enumerate(blocks) if norm("text", m["label"]) in norm("text", b)), None)
        held = at is not None and at + 1 < len(blocks) and bool(MEDIA_TAG.match(blocks[at + 1]))
        print(("held " if held else "NOT YET ADDED ") + m["file"])
        ok = ok and held
    files = len(MEDIA_TAG.findall(content))
    expected = len(plan["attach"]) + len(plan["manual"])
    print(f"files on the page: {files} of {expected}")
    ok = ok and files >= expected
    if plan.get("round"):
        if not parent_file:
            print("MISSING --parent: a round is checked with the original as the connector fetched it")
            ok = False
        else:
            pprops, pcontent = fetched(parent_file.read_text())
            status = pprops.get("Status")
            mine = page_id(got.get("url", "")) if got.get("url") else ""
            first = next((b.strip() for b in re.split(r"\n\s*\n", pcontent) if b.strip()), "")
            line_ok = first.startswith(plan["round"]["line"].strip()) and mine and mine in first.replace("-", "")
            print(f"original: Status {status!r}, top line {'links this round' if line_ok else 'MISSING'}")
            ok = ok and status == plan["round"]["status"] and bool(line_ok)
    print("read back: " + ("matches" if ok else "DIFFERS"))
    return 0 if ok else 1


def send_upload(path: Path, url: str, auth: str) -> int:
    """Send one file to the upload URL the connector's create-file-upload returned. Exit 3 when the session can't
    reach it (Claude's Free plan reaches package managers only): the reporter then adds that file by hand."""
    boundary = uuid.uuid4().hex
    ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    data = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{path.name}"\r\n'
            f'Content-Type: {ctype}\r\n\r\n').encode() + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(url, method="POST", data=data, headers={
        "Authorization": auth if auth.lower().startswith("bearer ") else f"Bearer {auth}",
        "Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            got = json.loads(resp.read())
    except urllib.error.HTTPError as err:
        if err.code in (403, 407) and "notion" not in err.read().decode("utf-8", "replace").lower():
            print(f"REFUSED {path.name}: this session can't reach {urllib.parse.urlsplit(url).netloc}; "
                  "the reporter adds this file by hand")
            return 3
        sys.exit(f"Notion answered {err.code} to the upload of {path.name}")
    except urllib.error.URLError as err:
        print(f"REFUSED {path.name}: this session can't reach {urllib.parse.urlsplit(url).netloc} ({err.reason}); "
              "the reporter adds this file by hand")
        return 3
    if got.get("status") != "uploaded" or got.get("content_length") not in (None, path.stat().st_size):
        sys.exit(f"{path.name}: upload answered status {got.get('status')!r}, {got.get('content_length')} bytes")
    print(f"uploaded {path.name}: {path.stat().st_size} bytes; place it with {got.get('markdown_source')}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("post"); p.add_argument("dir", type=Path)
    s = sub.add_parser("status"); s.add_argument("page"); s.add_argument("status")
    for x in (p, s):
        x.add_argument("--dry-run", action="store_true"); x.add_argument("--schema", type=Path)
    f = sub.add_parser("fetch"); f.add_argument("dir", type=Path); f.add_argument("--dry-run", action="store_true")
    m = sub.add_parser("manifest"); m.add_argument("dir", type=Path)
    m.add_argument("--page", required=True, action="append", help="repeatable: every page that may hold the files")
    m.add_argument("--dry-run", action="store_true")
    v = sub.add_parser("preview"); v.add_argument("dir", type=Path)
    c = sub.add_parser("connector"); c.add_argument("dir", type=Path)
    c.add_argument("--schema", type=Path, required=True, help="the data source as the Notion connector fetched it")
    r = sub.add_parser("verify"); r.add_argument("dir", type=Path)
    r.add_argument("--page", type=Path, required=True, help="the posted page as the Notion connector fetched it")
    r.add_argument("--parent", type=Path, help="for a round: the original as the Notion connector fetched it")
    u = sub.add_parser("upload"); u.add_argument("file", type=Path)
    u.add_argument("--url", required=True); u.add_argument("--auth", required=True)
    a = ap.parse_args()
    if a.cmd == "preview":
        return preview(a.dir)
    if a.cmd == "connector":
        return connector(a.dir, a.schema)
    if a.cmd == "verify":
        return verify(a.dir, a.page, a.parent)
    if a.cmd == "upload":
        return send_upload(a.file, a.url, a.auth)
    if a.cmd in ("fetch", "manifest"):
        n = Notion(read_token(), False)
        return fetch(n, a.dir, a.dry_run) if a.cmd == "fetch" else manifest(n, a.dir, a.page, a.dry_run)
    if a.dry_run != bool(a.schema):
        ap.error("--dry-run takes --schema, and --schema is only for --dry-run")
    n = Notion(None if a.dry_run else read_token(), a.dry_run)
    schema = json.loads(a.schema.read_text()) if a.dry_run else n.call("GET", f"/data_sources/{DATA_SOURCE}")
    return post(n, schema, a.dir) if a.cmd == "post" else status(n, schema, a.page, a.status)


if __name__ == "__main__":
    sys.exit(main())
