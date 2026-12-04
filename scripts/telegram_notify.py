"""Send a Horizon Markdown digest (or a plain notice) to a Telegram chat.

Reads TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID from the environment. The bot
token is never printed: errors report only Telegram's own description.

Usage:
    python scripts/telegram_notify.py --summaries-dir data/summaries --since 1765000000
    python scripts/telegram_notify.py --text "Run failed"
    python scripts/telegram_notify.py --file digest.md --dry-run
"""

import argparse
import html
import os
import re
import sys
import time
from pathlib import Path

import httpx

LIMIT = 3900  # Telegram rejects messages over 4096 characters.
DISCLAIMER = "Информационный материал, не инвестиционная рекомендация."
NO_ITEMS = "Дайджест ETF: за этот период новых записей по вашим фондам и темам нет."

_LINK = re.compile(r"\[((?:\\.|[^\]\\])*)\]\((https?://[^\s)]+)\)")
_ANCHOR_LINK = re.compile(r"\[((?:\\.|[^\]\\])*)\]\(#[^)]*\)")
_BOLD = re.compile(r"(?<!\\)\*\*(.+?)(?<!\\)\*\*")
_MD_ESCAPE = re.compile(r"\\([\\`*_{}\[\]<>()#+\-.!|~])")
_TOC_ENTRY = re.compile(r"^\d+\. \[.*\]\(#[^)]*\)")
_HEADING = re.compile(r"^#{1,6} +(.*)$")
_TAG = re.compile(r"<[^>]+>")


def _plain(text: str) -> str:
    """Markdown text without links or bold -> HTML-escaped text."""
    text = text.replace("`", "")
    # Horizon already HTML-escapes its Markdown; undo that before escaping once.
    return html.escape(html.unescape(_MD_ESCAPE.sub(r"\1", text)), quote=False)


def _styled(text: str) -> str:
    """Render **bold** spans; everything else becomes escaped text."""
    parts = _BOLD.split(text)
    return "".join(
        f"<b>{_plain(part)}</b>" if index % 2 else _plain(part)
        for index, part in enumerate(parts)
    )


def _inline(text: str) -> str:
    """Render one Markdown line as Telegram HTML."""
    text = _ANCHOR_LINK.sub(r"\1", text)
    out = []
    position = 0
    for match in _LINK.finditer(text):
        out.append(_styled(text[position:match.start()]))
        url = html.escape(html.unescape(match.group(2)), quote=True)
        out.append(f'<a href="{url}">{_plain(match.group(1))}</a>')
        position = match.end()
    out.append(_styled(text[position:]))
    return "".join(out)


def _convert_section(lines: list[str]) -> str:
    out = []
    in_details = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("<details"):
            in_details = "</details>" not in stripped
            continue
        if in_details:
            in_details = "</details>" not in stripped
            continue
        if stripped.startswith("<a id="):
            continue
        heading = _HEADING.match(stripped)
        if heading:
            out.append(f"<b>{_inline(heading.group(1))}</b>")
        elif stripped.startswith("> "):
            out.append(f"<i>{_inline(stripped[2:])}</i>")
        else:
            out.append(_inline(stripped))
    text = "\n".join(out)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def markdown_to_blocks(markdown: str) -> list[str]:
    """Split a Horizon digest into Telegram HTML blocks, one per item."""
    sections: list[list[str]] = [[]]
    for line in markdown.splitlines():
        if line.strip() == "---":
            sections.append([])
        else:
            sections[-1].append(line)

    blocks = []
    for section in sections:
        # The table of contents repeats every title; Telegram has no anchors.
        if any(_TOC_ENTRY.match(line.strip()) for line in section):
            continue
        block = _convert_section(section)
        if block:
            blocks.append(block)
    return blocks


def _split_long(block: str) -> list[str]:
    """Split an oversized block on line boundaries (tags never span lines)."""
    pieces, current = [], ""
    for line in block.split("\n"):
        if len(line) > LIMIT:
            line = html.escape(html.unescape(_TAG.sub("", line))[: LIMIT - 200], quote=False)
        candidate = f"{current}\n{line}" if current else line
        if len(candidate) > LIMIT and current:
            pieces.append(current)
            current = line
        else:
            current = candidate
    if current:
        pieces.append(current)
    return pieces


def pack(blocks: list[str]) -> list[str]:
    """Group blocks into messages that fit Telegram's size limit."""
    messages, current = [], ""
    for block in blocks:
        for piece in _split_long(block) if len(block) > LIMIT else [block]:
            candidate = f"{current}\n\n{piece}" if current else piece
            if len(candidate) > LIMIT and current:
                messages.append(current)
                current = piece
            else:
                current = candidate
    if current:
        messages.append(current)
    return messages


def _post(client: httpx.Client, url: str, payload: dict) -> tuple[int, dict]:
    try:
        response = client.post(url, json=payload)
    except httpx.HTTPError as exc:
        # Never print the exception text: it can contain the request URL.
        raise SystemExit(f"Telegram request failed: {type(exc).__name__}") from None
    try:
        body = response.json()
    except ValueError:
        body = {}
    return response.status_code, body


def send(messages: list[str], token: str, chat_id: str) -> None:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    with httpx.Client(timeout=30.0) as client:
        for number, message in enumerate(messages, start=1):
            payload = {
                "chat_id": chat_id,
                "text": message,
                "parse_mode": "HTML",
                "link_preview_options": {"is_disabled": True},
            }
            status, body = _post(client, url, payload)
            if status == 429:
                wait = min(int(body.get("parameters", {}).get("retry_after", 5)), 60)
                time.sleep(wait)
                status, body = _post(client, url, payload)
            if status == 400:
                # Formatting was rejected: resend the same text without markup.
                payload.pop("parse_mode")
                payload["text"] = html.unescape(_TAG.sub("", message))
                status, body = _post(client, url, payload)
            if status != 200:
                description = body.get("description", "no description")
                raise SystemExit(
                    f"Telegram rejected message {number}/{len(messages)}: "
                    f"HTTP {status}: {description}"
                )
            time.sleep(1.1)
    print(f"Sent {len(messages)} Telegram message(s).")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--text", help="Send this plain text instead of a digest")
    source.add_argument("--file", type=Path, help="Send this Markdown digest")
    source.add_argument(
        "--summaries-dir", type=Path, help="Send digests written since --since"
    )
    parser.add_argument("--since", type=float, default=0.0, help="Unix timestamp")
    parser.add_argument("--language", default="ru")
    parser.add_argument("--dry-run", action="store_true", help="Print, do not send")
    args = parser.parse_args()

    if args.text is not None:
        messages = pack([html.escape(args.text, quote=False)])
    else:
        if args.file:
            files = [args.file]
        else:
            files = sorted(
                path
                for path in args.summaries_dir.glob(f"horizon-*-{args.language}.md")
                if path.stat().st_mtime >= args.since
            )
        blocks: list[str] = []
        for path in files:
            blocks.extend(markdown_to_blocks(path.read_text(encoding="utf-8")))
        if not blocks:
            blocks = [html.escape(NO_ITEMS, quote=False)]
        blocks.append(f"<i>{html.escape(DISCLAIMER, quote=False)}</i>")
        messages = pack(blocks)

    if args.dry_run:
        sys.stdout.reconfigure(encoding="utf-8")
        for number, message in enumerate(messages, start=1):
            print(f"===== message {number}/{len(messages)} ({len(message)} chars) =====")
            print(message)
        return

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise SystemExit("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must both be set.")
    send(messages, token, chat_id)


if __name__ == "__main__":
    main()
