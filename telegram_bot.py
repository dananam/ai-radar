#!/usr/bin/env python3
"""
AI & Cyber Security Radar — Interactive Telegram Q&A Bot (Zero Dependencies)

Answers questions about the latest AI models, pricing, platform updates,
Hong Kong (HKCERT) advisories, Global (CISA KEV) CVEs, and AI news using
the live radar dataset at https://dananam.github.io/ai-radar/data.json
and Gemini (gemini-3.5-flash-lite).

Required env vars:
  TELEGRAM_BOT_TOKEN  - Bot token from @BotFather
  GEMINI_API_KEY      - Google AI Studio API key

Optional env vars:
  TELEGRAM_CHAT_ID    - If set, restricts bot replies to this chat ID only
  RADAR_DATA_URL      - Default: https://dananam.github.io/ai-radar/data.json
  GEMINI_MODEL        - Default: gemini-3.5-flash-lite

Run:
  python3 telegram_bot.py
"""

from __future__ import annotations

import html
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

DATA_URL = os.environ.get("RADAR_DATA_URL", "https://dananam.github.io/ai-radar/data.json")
BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
ALLOWED_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
USER_AGENT = "AIRadarTelegramBot/1.0"

_cache: dict[str, Any] = {"ts": 0.0, "data": None}


def tg_call(method: str, payload: dict[str, Any], timeout: int = 35) -> dict[str, Any]:
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/{method}"
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json", "User-Agent": USER_AGENT}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def get_radar_data(force: bool = False) -> dict[str, Any]:
    now = time.time()
    if not force and _cache["data"] and (now - _cache["ts"] < 600):
        return _cache["data"]
    req = urllib.request.Request(DATA_URL, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    _cache["ts"] = now
    _cache["data"] = data
    return data


def build_context(data: dict[str, Any]) -> str:
    meta = data.get("meta") or {}
    brief = data.get("dailySummary") or {}
    models = data.get("models") or []
    news = data.get("news") or []
    platforms = data.get("platformUpdates") or []
    incidents = data.get("incidents") or []
    deadlines = data.get("deadlines") or []

    parts = [
        f"RADAR LAST UPDATED (UTC): {meta.get('lastUpdatedUtc', 'unknown')}",
        f"DAILY BRIEF HEADLINE: {brief.get('headline', '')}",
        "DAILY BRIEF BULLETS:\n" + "\n".join(f"- {b}" for b in brief.get("bullets", [])),
        "MODELS & LIVE API PRICING ($/1M tokens):\n" + "\n".join(
            f"- {m['name']} ({m['provider']}, {m['tier']}{', Open-Weight ' + str(m.get('license','')) if m.get('openWeight') else ''}): "
            f"intel={m['intelligence']}, in=${m['input']}, out=${m['output']}, ctx={m['contextK']}K | {m['abilities'][:120]}"
            for m in models
        ),
        "PLATFORM UPDATES (Copilot, Gemini, Grok, ChatGPT, Claude):\n" + "\n".join(
            f"- [{u['platform']} | {u['date']}] {u['title']}: {u['summary'][:160]}"
            for u in platforms
        ),
        "LATEST AI NEWS:\n" + "\n".join(
            f"- [{n['date']} | {n['source']}] {n['title']}: {n.get('summary', '')[:140]} ({n.get('url', '')})"
            for n in news[:25]
        ),
        "SECURITY INCIDENTS & CVES (HKCERT, CISA KEV, NVD AI):\n" + "\n".join(
            f"- [{i['severity']} | {i['platform']} | {i['date']}] {i['id']} - {i['title']}: {i.get('summary', '')[:150]} | Action: {i.get('action', '')[:120]}"
            for i in incidents[:30]
        ),
        "UPCOMING DEADLINES:\n" + "\n".join(
            f"- {d['date']} ({d['vendor']}): {d['text']}" for d in deadlines
        ),
    ]
    return "\n\n".join(parts)


def ask_gemini(question: str, data: dict[str, Any]) -> str:
    if not GEMINI_KEY:
        return "GEMINI_API_KEY is not configured on the bot host."
    ctx = build_context(data)
    prompt = (
        "You are the AI & Cyber Security Radar Telegram assistant.\n"
        "Answer the user's question concisely and accurately using ONLY the live radar data below.\n"
        "Use plain text or simple bullet points (no complex Markdown tables). Include dates, CVE IDs, prices, or source names when relevant. "
        "Keep answers under 1,600 characters.\n\n"
        f"=== LIVE RADAR DATA ===\n{ctx}\n\n"
        f"=== USER QUESTION ===\n{question}"
    )
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{urllib.parse.quote(GEMINI_MODEL)}:generateContent?key={urllib.parse.quote(GEMINI_KEY)}"
    )
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.25, "maxOutputTokens": 700},
    }).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json", "User-Agent": USER_AGENT}, method="POST")
    with urllib.request.urlopen(req, timeout=25) as resp:
        res = json.loads(resp.read().decode("utf-8"))
    return res["candidates"][0]["content"]["parts"][0]["text"].strip()


def format_command(cmd: str, data: dict[str, Any]) -> str | None:
    c = cmd.split()[0].split("@")[0].lower()
    if c in ("/start", "/help"):
        return (
            "📡 <b>AI &amp; Cyber Security Radar Bot</b>\n\n"
            "Ask me anything about today's AI models, pricing, Copilot/Gemini/Grok updates, "
            "or Hong Kong &amp; Global security incidents!\n\n"
            "<b>Quick Commands:</b>\n"
            "/brief — Today's AI Executive Brief\n"
            "/hk — Latest Hong Kong (HKCERT) alerts\n"
            "/kev — Latest Global CISA KEV exploited CVEs\n"
            "/models — Top AI models &amp; live API prices\n\n"
            "<b>Or just ask naturally:</b>\n"
            "• <i>What are the latest HK security incidents?</i>\n"
            "• <i>Compare Gemini 4 Neon vs Claude Sonnet 5.5</i>\n"
            "• <i>Any critical Copilot or MCP vulnerabilities?</i>"
        )
    if c == "/brief":
        b = data.get("dailySummary") or {}
        lines = [f"<b>🧠 {html.escape(b.get('headline', 'Daily Brief'))}</b>", f"<i>Risk: {html.escape(b.get('riskLevel', 'Elevated'))}</i>", ""]
        lines.extend(f"• {html.escape(x)}" for x in (b.get("bullets") or []))
        lines.append('\n🔗 <a href="https://dananam.github.io/ai-radar/">Open Dashboard</a>')
        return "\n".join(lines)
    if c == "/hk":
        items = [i for i in data.get("incidents", []) if i.get("platform") == "Hong Kong (HKCERT)"][:6]
        if not items:
            return "No Hong Kong (HKCERT) advisories found in current snapshot."
        lines = ["<b>🇭🇰 Latest Hong Kong (HKCERT) Advisories</b>", ""]
        for i in items:
            lines.append(f"• <b>[{html.escape(i['severity'])}]</b> ({html.escape(i['date'])}) {html.escape(i['title'])}")
        return "\n".join(lines)
    if c == "/kev":
        items = [i for i in data.get("incidents", []) if i.get("platform") == "Global (CISA KEV)"][:6]
        if not items:
            return "No CISA KEV items found in current snapshot."
        lines = ["<b>🌍 Latest Global Actively Exploited (CISA KEV)</b>", ""]
        for i in items:
            lines.append(f"• <b>{html.escape(i['id'])}</b> ({html.escape(i['date'])}) {html.escape(i['title'])}")
        return "\n".join(lines)
    if c == "/models":
        top = sorted(data.get("models", []), key=lambda m: m.get("intelligence", 0), reverse=True)[:8]
        lines = ["<b>🤖 Top AI Models &amp; Live API Prices ($/1M)</b>", ""]
        for m in top:
            lines.append(f"• <b>{html.escape(m['name'])}</b> — Intel {m['intelligence']} | ${m['input']} in / ${m['output']} out")
        return "\n".join(lines)
    return None


def main() -> int:
    if not BOT_TOKEN:
        print("Error: TELEGRAM_BOT_TOKEN is required.", file=sys.stderr)
        return 1
    print(f"AI Radar Telegram Bot started (model={GEMINI_MODEL}, data={DATA_URL})")
    if ALLOWED_CHAT_ID:
        print(f"Restricted to chat_id={ALLOWED_CHAT_ID}")
    offset = 0
    while True:
        try:
            updates = tg_call("getUpdates", {"offset": offset, "timeout": 30}, timeout=40)
            for upd in updates.get("result", []):
                offset = upd["update_id"] + 1
                msg = upd.get("message") or {}
                chat_id = str((msg.get("chat") or {}).get("id", ""))
                text = (msg.get("text") or "").strip()
                if not chat_id or not text:
                    continue
                if ALLOWED_CHAT_ID and chat_id != ALLOWED_CHAT_ID:
                    continue

                try:
                    data = get_radar_data(force=(text.lower() == "/refresh"))
                    cmd_reply = format_command(text, data) if text.startswith("/") else None
                    if cmd_reply:
                        tg_call("sendMessage", {"chat_id": chat_id, "text": cmd_reply[:4000], "parse_mode": "HTML", "disable_web_page_preview": True})
                    else:
                        tg_call("sendChatAction", {"chat_id": chat_id, "action": "typing"})
                        answer = ask_gemini(text, data)
                        tg_call("sendMessage", {"chat_id": chat_id, "text": answer[:4000], "disable_web_page_preview": True})
                except Exception as exc:
                    tg_call("sendMessage", {"chat_id": chat_id, "text": f"Sorry, I hit an error: {type(exc).__name__}"})
        except KeyboardInterrupt:
            print("\nBot stopped.")
            return 0
        except Exception as exc:
            print(f"Polling error: {exc}", file=sys.stderr)
            time.sleep(3)


if __name__ == "__main__":
    sys.exit(main())
