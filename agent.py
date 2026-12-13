"""
Strategic Intelligence & Investigation Method Agent
Runs every 2 days via GitHub Actions, gathers 2 stories across 4 domains using
Gemini + Google Search grounding, teaches 1 non-repeating intermediate
investigation method, emails the digest via Gmail SMTP, and updates memory.json.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

import markdown
from google import genai
from google.genai import types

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


def build_prompt(memory: dict, today_iso: str) -> str:
    tracks = memory["track_rotation"]
    track_idx = memory["next_track_index"] % len(tracks)
    current_track = tracks[track_idx]
    taught_methods = memory.get("taught_methods", [])
    recent_stories = memory.get("recent_stories", [])

    return f"""You are a senior strategic intelligence analyst and tradecraft instructor.
Today's date is {today_iso}.

Use Google Search to gather the highest-signal strategic intelligence developments from the LAST 48 HOURS.

### Rules for Part 1: Strategic Intelligence Briefing (8 Stories Total)
Select EXACTLY 2 distinct, high-impact stories for EACH of these 4 domains:
1. Geopolitics & Security (2 stories)
2. Economic & Competitive Intelligence (2 stories)
3. Cyber & OSINT (2 stories)
4. Regulatory, Tech & Financial Crime (2 stories)

Do NOT repeat any of these recently covered stories:
{json.dumps(recent_stories, indent=2)}

For EACH story include:
- **Headline**
- **What Happened:** 2-3 crisp, factual sentences.
- **Strategic Implication ("So What?"):** 1-2 sentences on second-order effects, risks, or watchpoints.
- **Source(s):** Direct Markdown links to reputable reporting.

### Rules for Part 2: Investigation Method of the Day (1 Intermediate Lesson)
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
1. First, write the complete, clean Markdown email digest starting with:
   `# Strategic Intelligence Digest — {today_iso}`
2. At the VERY END of your response, append a machine-readable JSON block wrapped in
   `<!-- METADATA_START -->` and `<!-- METADATA_END -->` using this exact schema:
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


def generate_digest(memory: dict, today_iso: str) -> tuple[str, dict]:
    api_key = os.environ["GEMINI_API_KEY"]
    model_name = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")

    client = genai.Client(api_key=api_key)
    prompt = build_prompt(memory, today_iso)

    response = client.models.generate_content(
        model=model_name,
        contents=prompt,
        config=types.GenerateContentConfig(
            tools=[types.Tool(google_search=types.GoogleSearch())],
            temperature=0.3,
        ),
    )

    raw_text = (response.text or "").strip()
    if not raw_text:
        raise RuntimeError("Gemini returned an empty response.")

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

    digest_md, metadata = generate_digest(memory, today_iso)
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
