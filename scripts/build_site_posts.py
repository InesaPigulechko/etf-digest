"""Rebuild the website's posts (docs/_posts) from the archived digests.

Every run regenerates all posts from data/summaries, so the site always shows
exactly the digests kept in the archive.
"""

import re
from pathlib import Path

SUMMARIES = Path("data/summaries")
POSTS = Path("docs/_posts")
LANGUAGE = "ru"
DISCLAIMER = "Информационный материал, не инвестиционная рекомендация."
_NAME = re.compile(rf"^horizon-(\d{{4}})-(\d{{2}})-(\d{{2}})-{LANGUAGE}\.md$")


def main() -> None:
    POSTS.mkdir(parents=True, exist_ok=True)
    for old in POSTS.glob("*.md"):
        old.unlink()

    count = 0
    for path in sorted(SUMMARIES.glob(f"horizon-*-{LANGUAGE}.md")):
        match = _NAME.match(path.name)
        if not match:
            continue
        year, month, day = match.groups()
        body = path.read_text(encoding="utf-8").strip()
        # The page title replaces the digest's own H1.
        if body.startswith("# "):
            body = body.split("\n", 1)[1].strip() if "\n" in body else ""
        front_matter = (
            "---\n"
            "layout: default\n"
            f'title: "Дайджест ETF: {day}.{month}.{year}"\n'
            f"date: {year}-{month}-{day}\n"
            f"lang: {LANGUAGE}\n"
            "---\n\n"
        )
        post = POSTS / f"{year}-{month}-{day}-summary-{LANGUAGE}.md"
        post.write_text(
            f"{front_matter}{body}\n\n*{DISCLAIMER}*\n", encoding="utf-8"
        )
        count += 1
    print(f"Built {count} post(s).")


if __name__ == "__main__":
    main()
