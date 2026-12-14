"""
Strategic Intelligence & Investigation Method Agent (100% Free Cloud Edition)
Runs every 2 days via GitHub Actions:
  1. Fetches live 48-hour news across 4 domains from curated RSS feeds.
  2. Synthesizes 8 high-signal stories + 1 non-repeating intermediate
     investigation method using GitHub Models (free via GITHUB_TOKEN).
  3. Emails the formatted HTML digest via Gmail SMTP.
  4. Updates memory.json so stories and methods never repeat.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
import smtplib
import urllib.request
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

import feedparser
import markdown
from openai import OpenAI

BASE_DIR = Path(__file__).resolve().parent
MEMORY_PATH = BASE_DIR / "memory.json"
LATEST_DIGEST_PATH = BASE_DIR / "latest_digest.md"

DEFAULT_MEMORY = {
    "last_run": None,
    "taught_methods": [],
    "recent_stories": [],
    "track_rotation": [
        "Structured Analytic Techniques",
        "OSINT and Digital Verification",
        "Source and Human Tradecraft",
        "Financial and Supply-Chain Investigation",
    ],
    "next_track_index": 0,
}

DOMAIN_FEEDS: dict[str, list[str]] = {
    "Geopolitics & Security": [
        "https://news.google.com/rss/search?q=geopolitics+OR+defense+OR+NATO+OR+intelligence+when:2d&hl=en-US&gl=US&ceid=US:en",
        "https://feeds.bbci.co.uk/news/world/rss.xml",
        "https://www.aljazeera.com/xml/rss/all.xml",
    ],
    "Economic & Competitive Intelligence": [
        "https://news.google.com/rss/search?q=sanctions+OR+%22export+controls%22+OR+%22supply+chain%22+OR+tariffs+when:2d&hl=en-US&gl=US&ceid=US:en",
        "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100727362",
    ],
    "Cyber & OSINT": [
        "https://feeds.feedburner.com/TheHackersNews",
        "https://www.bleepingcomputer.com/feed/",
        "https://www.cisa.gov/cybersecurity-advisories/all.xml",
    ],
    "Regulatory, Tech & Financial Crime": [
        "https://news.google.com/rss/search?q=AML+OR+%22money+laundering%22+OR+OFAC+OR+FinCEN+OR+%22AI+Act%22+when:2d&hl=en-US&gl=US&ceid=US:en",
        "https://techcrunch.com/feed/",
    ],
}

EMAIL_CSS = """
body {
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
  line-height: 1.6;
  color: #1f2937;
  max-width: 760px;
  margin: 0 auto;
  padding: 24px;
  background-color: #ffffff;
}
h1 { font-size: 24px; color: #0f172a; border-bottom: 2px solid #0f172a; padding-bottom: 8px; }
h2 { font-size: 19px; color: #1e3a8a; margin-top: 28px; border-bottom: 1px solid #e5e7eb; padding-bottom: 4px; }
h3 { font-size: 16px; color: #111827; margin-top: 18px; }
a { color: #2563eb; text-decoration: none; }
a:hover { text-decoration: underline; }
ul, ol { padding-left: 20px; }
li { margin-bottom: 6px; }
blockquote {
  border-left: 4px solid #2563eb;
  margin: 16px 0;
  padding: 8px 16px;
  background-color: #f8fafc;
  color: #334155;
}
hr { border: 0; border-top: 1px solid #e5e7eb; margin: 24px 0; }
code { background: #f1f5f9; padding: 2px 5px; border-radius: 4px; font-size: 90%; }
"""


def load_memory() -> dict:
    if not MEMORY_PATH.exists():
        return DEFAULT_MEMORY.copy()
    with MEMORY_PATH.open("r", encoding="utf-8") as f:
        data = json.load(f)
    for k, v in DEFAULT_MEMORY.items():
        data.setdefault(k, v)
    return data


def save_memory(memory: dict) -> None:
    with MEMORY_PATH.open("w", encoding="utf-8") as f:
        json.dump(memory, f, indent=2, ensure_ascii=False)
        f.write("\n")


def clean_html(raw: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def fetch_rss_news(max_per_domain: int = 8) -> dict[str, list[dict]]:
    results: dict[str, list[dict]] = {}
    headers = {"User-Agent": "StrategicIntelAgent/1.0"}

    for domain, urls in DOMAIN_FEEDS.items():
        items: list[dict] = []
        seen_titles: set[str] = set()

        for url in urls:
            try:
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=15) as resp:
                    feed = feedparser.parse(resp.read())
            except Exception as exc:
                print(f"Warning: failed to fetch {url}: {exc}")
                continue

            for entry in feed.entries[:6]:
                title = clean_html(getattr(entry, "title", ""))
                link = getattr(entry, "link", "").strip()
                summary = clean_html(getattr(entry, "summary", ""))[:220]
                published = getattr(entry, "published", "")

                if not title or title.lower() in seen_titles:
                    continue
                seen_titles.add(title.lower())
                items.append(
                    {
                        "title": title,
                        "link": link,
                        "summary": summary,
                        "published": published,
                    }
                )
                if len(items) >= max_per_domain:
                    break
            if len(items) >= max_per_domain:
                break

        results[domain] = items
    return results


def build_prompt(memory: dict, news_by_domain: dict[str, list[dict]], today_iso: str) -> str:
    tracks = memory["track_rotation"]
    track_idx = memory["next_track_index"] % len(tracks)
    current_track = tracks[track_idx]
    taught_methods = memory.get("taught_methods", [])
    recent_stories = memory.get("recent_stories", [])

    news_blocks = []
    for domain, items in news_by_domain.items():
        lines = [f"### {domain}"]
        for idx, it in enumerate(items, 1):
            lines.append(
                f"{idx}. {it['title']} ({it['published']})\n"
                f"   Summary: {it['summary']}\n"
                f"   URL: {it['link']}"
            )
        news_blocks.append("\n".join(lines))
    news_text = "\n\n".join(news_blocks)

    return f"""You are a senior strategic intelligence analyst and tradecraft instructor.
Today's date is {today_iso}.

Below are live news items fetched from RSS feeds over the last 48 hours:

{news_text}

### Part 1: Strategic Intelligence Briefing (8 Stories Total)
From the candidates above, select EXACTLY 2 distinct, highest-signal stories for EACH of these 4 domains:
1. Geopolitics & Security (2 stories)
2. Economic & Competitive Intelligence (2 stories)
3. Cyber & OSINT (2 stories)
4. Regulatory, Tech & Financial Crime (2 stories)

Do NOT repeat any of these recently covered stories:
{json.dumps(recent_stories[-16:], indent=2)}

For EACH story include:
- **Headline**
- **What Happened:** 2-3 crisp, factual sentences grounded in the provided feed item.
- **Strategic Implication ("So What?"):** 1-2 sentences on second-order effects, risks, or watchpoints.
- **Source:** Use the exact URL provided above as a Markdown link.

### Part 2: Investigation Method of the Day (1 Intermediate Lesson)
- Selected Track: **{current_track}**
- Level: **Intermediate (practitioner-level tradecraft)**
- Do NOT repeat any of these already-taught methods:
{json.dumps(taught_methods, indent=2)}

Structure the mini-lesson with:
- **Method Name & Track**
- **When to Use It**
- **Step-by-Step Workflow** (3-5 concrete, repeatable steps)
- **Mini Case Example** (realistic 3-4 line scenario)
- **10-Minute Practice Drill** (an exercise the reader can try today)
- **Tools / Further Reading** (1-2 trusted references)

### Output Format (Strict)
1. Do NOT use Markdown tables — use clean headings (`##`, `###`) and bullet points so the email renders cleanly in Gmail on desktop and mobile.
2. First, write the complete, clean Markdown email digest starting with:
   `# Strategic Intelligence Digest — {today_iso}`
3. At the VERY END, append a machine-readable JSON block wrapped in
   `<!-- METADATA_START -->` and `<!-- METADATA_END -->`:
<!-- METADATA_START -->
{{
  "method_name": "<exact name of the investigation method taught today>",
  "story_headlines": [
    "<headline 1>",
    "<headline 2>",
    "<headline 3>",
    "<headline 4>",
    "<headline 5>",
    "<headline 6>",
    "<headline 7>",
    "<headline 8>"
  ]
}}
<!-- METADATA_END -->
"""


def pick_available_model(client: OpenAI, preferred: str) -> str:
    try:
        available = [m.id for m in client.models.list().data]
    except Exception:
        return preferred

    if preferred in available:
        return preferred

    skip_terms = ("whisper", "guard", "tts", "embed", "moderation", "safeguard", "orpheus")
    chat_models = [m for m in available if not any(t in m.lower() for t in skip_terms)]
    for candidate in (
        "openai/gpt-oss-120b",
        "llama-3.3-70b-versatile",
        "openai/gpt-oss-20b",
        "llama-3.1-8b-instant",
    ):
        if candidate in chat_models:
            return candidate
    return chat_models[0] if chat_models else preferred


def generate_digest(
    memory: dict, news_by_domain: dict[str, list[dict]], today_iso: str
) -> tuple[str, dict]:
    api_key = os.environ["GROQ_API_KEY"]
    base_url = os.environ.get("LLM_BASE_URL", "https://api.groq.com/openai/v1")
    requested_model = os.environ.get("MODEL_NAME", "openai/gpt-oss-120b")

    client = OpenAI(
        base_url=base_url,
        api_key=api_key,
    )
    model_name = pick_available_model(client, requested_model)
    print(f"Using model: {model_name}")
    prompt = build_prompt(memory, news_by_domain, today_iso)

    response = client.chat.completions.create(
        model=model_name,
        messages=[
            {
                "role": "system",
                "content": "You are a senior strategic intelligence analyst and tradecraft instructor.",
            },
            {"role": "user", "content": prompt},
        ],
        temperature=0.3,
        max_tokens=15000,
    )

    if isinstance(response, str):
        raise RuntimeError(f"Unexpected non-JSON response from LLM endpoint: {response[:300]}")

    raw_text = (response.choices[0].message.content or "").strip()
    if not raw_text:
        raise RuntimeError("Model returned an empty response.")

    metadata = {"method_name": None, "story_headlines": []}
    match = re.search(
        r"<!--\s*METADATA_START\s*-->(.*?)<!--\s*METADATA_END\s*-->",
        raw_text,
        flags=re.DOTALL,
    )
    if match:
        json_block = match.group(1).strip()
        json_block = re.sub(r"^```(?:json)?\s*|\s*```$", "", json_block).strip()
        try:
            metadata = json.loads(json_block)
        except json.JSONDecodeError:
            pass
        digest_md = raw_text[: match.start()].strip()
    else:
        digest_md = raw_text

    return digest_md, metadata


def send_email(subject: str, digest_md: str) -> None:
    smtp_user = os.environ["SMTP_USER"]
    smtp_password = os.environ["SMTP_APP_PASSWORD"]
    recipient = os.environ.get("RECIPIENT_EMAIL", smtp_user)
    smtp_host = os.environ.get("SMTP_HOST", "smtp.gmail.com")
    smtp_port = int(os.environ.get("SMTP_PORT", "465"))

    html_body = markdown.markdown(
        digest_md,
        extensions=["extra", "sane_lists", "nl2br"],
    )
    full_html = (
        f"<!doctype html><html><head><meta charset='utf-8'>"
        f"<style>{EMAIL_CSS}</style></head><body>{html_body}</body></html>"
    )

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = smtp_user
    msg["To"] = recipient
    msg.attach(MIMEText(digest_md, "plain", "utf-8"))
    msg.attach(MIMEText(full_html, "html", "utf-8"))

    with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=30) as server:
        server.login(smtp_user, smtp_password)
        server.sendmail(smtp_user, [recipient], msg.as_string())


def main() -> None:
    today_iso = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    memory = load_memory()

    print("Fetching live RSS news feeds...")
    news_by_domain = fetch_rss_news(max_per_domain=8)

    print("Generating digest with GitHub Models...")
    digest_md, metadata = generate_digest(memory, news_by_domain, today_iso)
    LATEST_DIGEST_PATH.write_text(digest_md + "\n", encoding="utf-8")

    subject = f"Strategic Intel Digest - {today_iso}"
    send_email(subject, digest_md)
    print(f"Email sent successfully: {subject}")

    memory["last_run"] = today_iso
    method_name = metadata.get("method_name")
    if method_name and method_name not in memory["taught_methods"]:
        memory["taught_methods"].append(method_name)

    new_headlines = metadata.get("story_headlines") or []
    combined_stories = (memory.get("recent_stories", []) + new_headlines)[-24:]
    memory["recent_stories"] = combined_stories
    memory["next_track_index"] = (memory["next_track_index"] + 1) % len(
        memory["track_rotation"]
    )

    save_memory(memory)
    print("memory.json updated.")


if __name__ == "__main__":
    main()
