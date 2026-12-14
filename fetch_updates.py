#!/usr/bin/env python3
"""
AI Radar Automated Live-Updater (Zero External Dependencies — Python 3.10+ Stdlib)

Fetches live AI model pricing, vendor blog/news RSS feeds, and AI security CVEs,
merges them with baseline_data.json, writes data.json, and builds a standalone
self-contained HTML dashboard from template.html.

Usage:
  python3 fetch_updates.py
  python3 fetch_updates.py --offline
  python3 fetch_updates.py --out /path/to/ai_radar_dashboard.html
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import email.utils
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
BASELINE_PATH = BASE_DIR / "baseline_data.json"
TEMPLATE_PATH = BASE_DIR / "template.html"
DATA_OUT_PATH = BASE_DIR / "data.json"
DIST_OUT_PATH = BASE_DIR / "dist" / "ai_radar_dashboard.html"

USER_AGENT = "AIRadarBot/1.0 (+https://github.com/ai-radar; stdlib urllib)"

RSS_FEEDS = [
    {"name": "OpenAI News", "url": "https://openai.com/news/rss.xml", "category": "Models & Research", "ai_filter": False},
    {"name": "Google AI Blog", "url": "https://blog.google/technology/ai/rss/", "category": "Models & Research", "ai_filter": False},
    {"name": "Microsoft Official Blog (AI)", "url": "https://blogs.microsoft.com/feed/", "category": "Agents & Products", "ai_filter": True},
    {"name": "AWS Machine Learning & Bedrock", "url": "https://aws.amazon.com/blogs/machine-learning/feed/", "category": "Agents & Products", "ai_filter": False},
    {"name": "Meta AI / Engineering", "url": "https://engineering.fb.com/category/ml-applications/feed/", "category": "Models & Research", "ai_filter": False},
    {"name": "Hugging Face Blog", "url": "https://huggingface.co/blog/feed.xml", "category": "Chips & Open Source", "ai_filter": False},
    {"name": "ArXiv cs.AI Research", "url": "https://rss.arxiv.org/rss/cs.AI", "category": "Models & Research", "ai_filter": False},
    {"name": "Simon Willison (AI Eng)", "url": "https://simonwillison.net/atom/everything/", "category": "Agents & Products", "ai_filter": True},
    {"name": "The Decoder", "url": "https://the-decoder.com/feed/", "category": "Models & Research", "ai_filter": False},
    {"name": "BleepingComputer (AI Security)", "url": "https://www.bleepingcomputer.com/feed/", "category": "Security & Policy", "ai_filter": True},
]

AI_SECURITY_KEYWORDS = (
    "copilot", "gemini", "claude", "chatgpt", "openai", "anthropic", "grok",
    "mcp", "model context protocol", "llm", "langchain", "ollama", "vllm",
    "vertex ai", "hugging face", "prompt injection", "ai agent", "post-quantum",
    "artificial intelligence", "deepseek", "qwen", "bedrock", "llama"
)

# Maps OpenRouter model slug patterns to baseline model IDs for live pricing updates
OPENROUTER_MODEL_MAP = {
    "openai/gpt-6.2-astra": "gpt-6-2-astra",
    "openai/gpt-6.2-sol": "gpt-6-2-sol",
    "openai/gpt-6.1-terra": "gpt-6-1-terra",
    "openai/gpt-6-luna": "gpt-6-luna",
    "anthropic/claude-fable-5.2": "claude-fable-5-2",
    "anthropic/claude-opus-5.5": "claude-opus-5-5",
    "anthropic/claude-sonnet-5.5": "claude-sonnet-5-5",
    "anthropic/claude-haiku-5.5": "claude-haiku-5-5",
    "google/gemini-4-neon": "gemini-4-neon",
    "google/gemini-4-carbon": "gemini-4-carbon",
    "google/gemini-4-argon": "gemini-4-argon",
    "google/gemini-4-hydrogen": "gemini-4-hydrogen",
    "google/gemini-3.8-flash": "gemini-3-8-flash",
    "x-ai/grok-4.7": "grok-4-7",
    "deepseek/deepseek-v4-pro": "deepseek-v4-pro",
    "deepseek/deepseek-v4.1-flash": "deepseek-v4-1-flash",
    "mistralai/mistral-large-3": "mistral-large-3",
    "qwen/qwen4-max": "qwen4-max",
    "qwen/qwen4-35b-a3b": "qwen4-35b-a3b",
    "meta-llama/llama-4-maverick": "meta-llama-4-maverick",
    "amazon/nova-pro-v1": "amazon-nova-pro",
    "moonshotai/kimi-k3.1-pro": "kimi-k3-1-pro",
    "minimax/minimax-m4": "minimax-m4",
}


def http_get(url: str, timeout: int = 8) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def strip_tags(text: str) -> str:
    cleaned = re.sub(r"<[^>]+>", " ", text or "")
    cleaned = html.unescape(cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def parse_date_str(raw: str) -> str:
    if not raw:
        return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    raw = raw.strip()
    m = re.match(r"(\d{4}-\d{2}-\d{2})", raw)
    if m:
        return m.group(1)
    try:
        parsed = email.utils.parsedate_to_datetime(raw)
        return parsed.strftime("%Y-%m-%d")
    except Exception:
        return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")


def fetch_rss_feed(feed: dict[str, Any], timeout: int) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    name = feed["name"]
    try:
        raw = http_get(feed["url"], timeout=timeout)
        root = ET.fromstring(raw)
        items: list[dict[str, Any]] = []

        # Support RSS 2.0 (<item>) and Atom (<entry>)
        entries = root.findall(".//item")
        is_atom = False
        if not entries:
            ns = {"a": "http://www.w3.org/2005/Atom"}
            entries = root.findall(".//a:entry", ns) or root.findall(".//{http://www.w3.org/2005/Atom}entry")
            is_atom = True

        for entry in entries[:15]:
            if is_atom:
                title = (entry.findtext("{http://www.w3.org/2005/Atom}title") or "").strip()
                summary = strip_tags(
                    entry.findtext("{http://www.w3.org/2005/Atom}summary")
                    or entry.findtext("{http://www.w3.org/2005/Atom}content")
                    or ""
                )
                link_el = entry.find("{http://www.w3.org/2005/Atom}link")
                link = link_el.attrib.get("href", "") if link_el is not None else ""
                pub = (
                    entry.findtext("{http://www.w3.org/2005/Atom}updated")
                    or entry.findtext("{http://www.w3.org/2005/Atom}published")
                    or ""
                )
            else:
                title = strip_tags(entry.findtext("title") or "")
                summary = strip_tags(entry.findtext("description") or "")
                link = (entry.findtext("link") or "").strip()
                pub = entry.findtext("pubDate") or entry.findtext("{http://purl.org/dc/elements/1.1/}date") or ""

            if not title:
                continue
            hay = f"{title} {summary}".lower()
            if feed.get("ai_filter") and not any(kw in hay for kw in AI_SECURITY_KEYWORDS):
                continue

            items.append({
                "id": f"rss-{abs(hash((name, title))) % 10**9}",
                "date": parse_date_str(pub),
                "category": feed["category"],
                "source": name,
                "title": title[:180],
                "summary": (summary[:300] + ("..." if len(summary) > 300 else "")) or "Latest update from official feed.",
                "url": link,
                "live": True,
            })
            if len(items) >= 5:
                break

        return {"name": name, "ok": True, "count": len(items), "status": "ok"}, items
    except Exception as exc:
        short_err = type(exc).__name__
        if isinstance(exc, urllib.error.HTTPError):
            short_err = f"HTTP {exc.code}"
        elif isinstance(exc, urllib.error.URLError):
            short_err = "blocked/offline"
        return {"name": name, "ok": False, "count": 0, "status": short_err}, []


def fetch_openrouter_prices(timeout: int) -> tuple[dict[str, Any], dict[str, tuple[float, float]]]:
    url = "https://openrouter.ai/api/v1/models"
    try:
        payload = json.loads(http_get(url, timeout=timeout).decode("utf-8"))
        updates: dict[str, tuple[float, float]] = {}
        for m in payload.get("data", []):
            slug = (m.get("id") or "").lower()
            target_id = OPENROUTER_MODEL_MAP.get(slug)
            if not target_id:
                continue
            pricing = m.get("pricing") or {}
            try:
                p_in = round(float(pricing.get("prompt", 0)) * 1_000_000, 4)
                p_out = round(float(pricing.get("completion", 0)) * 1_000_000, 4)
                if p_in > 0 or p_out > 0:
                    updates[target_id] = (p_in, p_out)
            except (TypeError, ValueError):
                continue
        return {"name": "OpenRouter Live Pricing", "ok": True, "count": len(updates), "status": "ok"}, updates
    except Exception as exc:
        short_err = f"HTTP {exc.code}" if isinstance(exc, urllib.error.HTTPError) else "blocked/offline"
        return {"name": "OpenRouter Live Pricing", "ok": False, "count": 0, "status": short_err}, {}


def fetch_nvd_ai_cves(timeout: int) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    # Query NVD API v2.0 for recent AI/Copilot/MCP CVEs in last 60 days
    now = dt.datetime.now(dt.timezone.utc)
    start = (now - dt.timedelta(days=60)).strftime("%Y-%m-%dT00:00:00.000")
    end = now.strftime("%Y-%m-%dT23:59:59.000")
    cves: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    any_ok = False
    last_err = "ok"
    for term in ("Microsoft Copilot", "Model Context Protocol", "LangChain"):
        query = urllib.parse.urlencode({
            "keywordSearch": term,
            "pubStartDate": start,
            "pubEndDate": end,
            "resultsPerPage": "6",
        })
        url = f"https://services.nvd.nist.gov/rest/json/cves/2.0?{query}"
        try:
            payload = json.loads(http_get(url, timeout=timeout).decode("utf-8"))
            any_ok = True
            for wrap in payload.get("vulnerabilities", []):
                cve = wrap.get("cve") or {}
                cve_id = cve.get("id")
                if not cve_id or cve_id in seen_ids:
                    continue
                descs = cve.get("descriptions") or []
                desc_en = next((d.get("value", "") for d in descs if d.get("lang") == "en"), "")
                hay = desc_en.lower()
                if not any(kw in hay for kw in AI_SECURITY_KEYWORDS):
                    continue
                seen_ids.add(cve_id)

                metrics = cve.get("metrics") or {}
                score = None
                for key in ("cvssMetricV31", "cvssMetricV30", "cvssMetricV40"):
                    if metrics.get(key):
                        score = metrics[key][0].get("cvssData", {}).get("baseScore")
                        break
                severity = "Critical" if (score and score >= 9.0) else ("High" if (score and score >= 7.0) else "Medium")

                platform = "MCP & Agents"
                if "copilot" in hay:
                    platform = "Microsoft Copilot"
                elif "gemini" in hay or "vertex" in hay:
                    platform = "Google Gemini"
                elif "claude" in hay or "cursor" in hay or "codex" in hay:
                    platform = "AI Coding Agents"

                cves.append({
                    "id": cve_id,
                    "date": parse_date_str(cve.get("published", "")),
                    "severity": severity,
                    "status": "Active Monitoring",
                    "platform": platform,
                    "vector": f"NVD CVSS {score}" if score else "NVD Advisory",
                    "title": f"{cve_id}: {desc_en[:95]}{'...' if len(desc_en) > 95 else ''}",
                    "summary": desc_en[:320] + ("..." if len(desc_en) > 320 else ""),
                    "impact": "Detected via live NVD CVE feed; verify exposure against internal AI software inventory.",
                    "action": f"Inspect full advisory at https://nvd.nist.gov/vuln/detail/{cve_id} and apply vendor patches.",
                    "url": f"https://nvd.nist.gov/vuln/detail/{cve_id}",
                    "live": True,
                })
        except Exception as exc:
            last_err = f"HTTP {exc.code}" if isinstance(exc, urllib.error.HTTPError) else "blocked/offline"
    return {"name": "NVD AI CVE Feed (v2.0)", "ok": any_ok, "count": len(cves), "status": "ok" if any_ok else last_err}, cves


def fetch_cisa_kev(timeout: int) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    url = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"
    try:
        payload = json.loads(http_get(url, timeout=max(timeout, 12)).decode("utf-8"))
        vulns = sorted(
            payload.get("vulnerabilities", []),
            key=lambda v: v.get("dateAdded", ""),
            reverse=True,
        )[:8]
        items: list[dict[str, Any]] = []
        for v in vulns:
            cve_id = v.get("cveID") or "CISA-KEV"
            ransomware = v.get("knownRansomwareCampaignUse", "Unknown")
            vendor = v.get("vendorProject", "Vendor")
            product = v.get("product", "Product")
            severity = "Critical" if str(ransomware).lower() == "known" else "High"
            items.append({
                "id": cve_id,
                "date": v.get("dateAdded", ""),
                "severity": severity,
                "status": "Actively Exploited",
                "platform": "Global (CISA KEV)",
                "vector": f"KEV · Ransomware: {ransomware}",
                "dueDate": v.get("dueDate", ""),
                "title": f"{vendor} {product}: {v.get('vulnerabilityName', cve_id)}",
                "summary": (v.get("shortDescription") or "")[:320],
                "impact": f"Confirmed exploited in the wild (CISA KEV). Federal remediation due: {v.get('dueDate', 'ASAP')}.",
                "action": v.get("requiredAction") or f"Apply vendor mitigation immediately for {cve_id}.",
                "url": f"https://nvd.nist.gov/vuln/detail/{cve_id}" if cve_id.startswith("CVE-") else "https://www.cisa.gov/known-exploited-vulnerabilities-catalog",
                "live": True,
            })
        return {"name": "Global CISA KEV (Actively Exploited)", "ok": True, "count": len(items), "status": "ok"}, items
    except Exception as exc:
        short_err = f"HTTP {exc.code}" if isinstance(exc, urllib.error.HTTPError) else "blocked/offline"
        return {"name": "Global CISA KEV (Actively Exploited)", "ok": False, "count": 0, "status": short_err}, []


def fetch_hkcert_advisories(timeout: int) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    feeds = [
        ("Bulletin", "https://www.hkcert.org/getrss/security-bulletin", 6),
        ("HK News", "https://www.hkcert.org/getrss/security-news", 4),
    ]
    items: list[dict[str, Any]] = []
    any_ok = False
    last_err = "ok"
    for kind, url, limit in feeds:
        try:
            raw = http_get(url, timeout=max(timeout, 12))
            root = ET.fromstring(raw)
            any_ok = True
            for idx, entry in enumerate(root.findall(".//item")[:limit], start=1):
                title = strip_tags(entry.findtext("title") or "")
                desc = strip_tags(entry.findtext("description") or "")
                link = (entry.findtext("link") or "").strip()
                pub = parse_date_str(entry.findtext("pubDate") or "")
                if not title:
                    continue
                low = f"{title} {desc}".lower()
                if any(k in low for k in ("extremely high", "critical", "zero-day", "ransomware", "breach")):
                    sev = "Critical"
                elif any(k in low for k in ("high", "microsoft", "exchange", "fortinet", "cisco", "exploit")):
                    sev = "High"
                else:
                    sev = "Medium"
                items.append({
                    "id": f"HKCERT-{pub.replace('-', '')}-{kind[:1]}{idx}",
                    "date": pub,
                    "severity": sev,
                    "status": "HK Advisory",
                    "platform": "Hong Kong (HKCERT)",
                    "vector": f"HKCERT {kind}",
                    "title": title[:160],
                    "summary": (desc[:300] + ("..." if len(desc) > 300 else "")) or f"Published by HKCERT ({kind}).",
                    "impact": "Hong Kong local cybersecurity advisory / incident alert from HKCERT.",
                    "action": f"Review full HKCERT guidance and remediation steps: {link or 'https://www.hkcert.org/security-bulletin'}",
                    "url": link or "https://www.hkcert.org/security-bulletin",
                    "live": True,
                })
        except Exception as exc:
            last_err = f"HTTP {exc.code}" if isinstance(exc, urllib.error.HTTPError) else "blocked/offline"
    return {"name": "Hong Kong HKCERT (Bulletins & News)", "ok": any_ok, "count": len(items), "status": "ok" if any_ok else last_err}, items


def send_telegram_update(data: dict[str, Any], timeout: int) -> dict[str, Any]:
    if os.environ.get("SKIP_TELEGRAM", "").strip() in ("1", "true", "yes"):
        return {"sent": False, "status": "skipped (SKIP_TELEGRAM=1)"}

    bot_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not (bot_token and chat_id):
        return {"sent": False, "status": "not configured (set TELEGRAM_BOT_TOKEN & TELEGRAM_CHAT_ID)"}

    brief = data.get("dailySummary") or {}
    yue = brief.get("telegramCantonese") or {}
    hk_sum = brief.get("hkSummary") or {}
    incidents = data.get("incidents") or []
    hk_top = [i for i in incidents if i.get("platform") == "Hong Kong (HKCERT)"][:2]
    kev_top = [i for i in incidents if i.get("platform") == "Global (CISA KEV)"][:2]
    hkt_now = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=8)).strftime("%Y年%m月%d日 %H:%M HKT")

    risk_map = {"High": "高風險 🔴", "Elevated": "偏高 🟠", "Moderate": "中等 🟡"}
    risk_raw = brief.get("riskLevel", "Elevated")
    risk_zh = risk_map.get(risk_raw, risk_raw)

    def esc(s: str) -> str:
        return html.escape(str(s or ""), quote=False)

    def fmt_bullet(b: str) -> str:
        for sep in ("：", ":"):
            if sep in b[:24]:
                head, rest = b.split(sep, 1)
                return f"• <b>{esc(head.strip())}：</b>{esc(rest.strip())}"
        return f"• {esc(b)}"

    headline_txt = yue.get("headline") or brief.get("headline", "")
    bullets_list = yue.get("bullets") or brief.get("bullets") or []
    hk_highlight = yue.get("hkHighlight") or hk_sum.get("headline", "")

    lines = [
        f"<b>📡 AI 及網絡安全雷達</b> — <code>{esc(hkt_now)}</code>",
        f"<b>風險級別：</b>{esc(risk_zh)}",
        f"<b>今日重點：</b>{esc(headline_txt)}",
        "",
    ]
    for b in bullets_list[:4]:
        lines.append(fmt_bullet(b))

    if hk_highlight or hk_top:
        lines.append("")
        if hk_highlight:
            lines.append(f"<b>🇭🇰 香港 AI 及網絡安全：</b>{esc(hk_highlight)}")
        else:
            lines.append("<b>🇭🇰 香港 (HKCERT) 最新警報：</b>")
        for i in hk_top:
            lines.append(f"• [{esc(i.get('severity'))}] {esc(i.get('title', '')[:105])}")

    if kev_top:
        lines.append("")
        lines.append("<b>🌍 全球已遭利用高危漏洞 (CISA KEV)：</b>")
        for i in kev_top:
            lines.append(f"• <b>{esc(i.get('id'))}</b> — {esc(i.get('title', '')[:100])}")

    lines.append("")
    lines.append('🔗 <a href="https://dananam.github.io/ai-radar/">打開即時儀表板</a> · 隨時喺度用廣東話問我任何問題！')

    msg = "\n".join(lines)[:4000]
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    body = json.dumps({
        "chat_id": chat_id,
        "text": msg,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }).encode("utf-8")
    try:
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json", "User-Agent": USER_AGENT}, method="POST")
        with urllib.request.urlopen(req, timeout=max(timeout, 15)) as resp:
            res = json.loads(resp.read().decode("utf-8"))
        return {"sent": bool(res.get("ok")), "status": "sent" if res.get("ok") else "api error"}
    except Exception as exc:
        short_err = f"HTTP {exc.code}" if isinstance(exc, urllib.error.HTTPError) else type(exc).__name__
        return {"sent": False, "status": f"failed ({short_err})"}


def build_fallback_summary(data: dict[str, Any], now_utc: str, reason: str) -> dict[str, Any]:
    news = data.get("news", [])
    incidents = data.get("incidents", [])
    models = sorted(data.get("models", []), key=lambda m: m.get("intelligence", 0), reverse=True)
    top_news = news[0] if news else {}
    top_cve = incidents[0] if incidents else {}
    top_model = models[0] if models else {}
    crits = sum(1 for i in incidents if i.get("severity") == "Critical")

    bullets = [
        f"Top News: {top_news.get('title', 'Latest AI updates synced')} ({top_news.get('source', 'RSS')}).",
        f"Models & Pricing: {top_model.get('name', 'Claude Fable 5.2')} leads intelligence ({top_model.get('intelligence', 65.0)}); {sum(1 for m in models if m.get('livePrice'))} of {len(models)} tracked models refreshed with live API rates.",
        f"Security Posture: {crits} Critical and {len(incidents)} total AI advisories tracked; latest highlight is {top_cve.get('id', 'CVE')} ({top_cve.get('platform', 'AI')}).",
        "Action Watch: OpenAI retires Custom GPTs (Dec 11) & GPT-5.6 (Dec 23); Gemini 3.8 Flash doubles Jan 1; Google Workspace enforces MCP-only Feb 1.",
    ]
    hk_incidents = [i for i in incidents if i.get("platform") == "Hong Kong (HKCERT)"]
    hk_top = hk_incidents[0] if hk_incidents else {}
    hk_updates = data.get("hkUpdates", [])
    hk_policy = hk_updates[0] if hk_updates else {}
    hk_summary = {
        "headline": f"Hong Kong AI & Security: {len(hk_incidents)} live HKCERT advisories active alongside HK's 18-measure cyber & Agentic AI rollout.",
        "bullets": [
            f"HK Security Watch: Latest HKCERT report is \"{hk_top.get('title', 'December security bulletins')}\" ({hk_top.get('date', 'recent')}); 339 PCPD data breach cases recorded in 2026 (+50% YoY).",
            f"HK AI Ecosystem: {hk_policy.get('title', 'HK Government adopts Agentic AI for critical infrastructure')} plus Cyberport's Know Your Agent (KYA) white paper and 3,000 PFLOPS AISC.",
            "HK Compliance Focus: Enforce HK CII Ordinance 12h/48h incident reporting SLAs, API permission audits, and HKCERT Community AI Security Scanning.",
        ],
    }

    telegram_yue = {
        "headline": f"今日同步咗 {len(news)} 則 AI 新聞、{len(models)} 個模型同 {len(incidents)} 項保安警報。",
        "bullets": [
            f"最新焦點：{top_news.get('title', '已同步最新 AI 資訊')}（{top_news.get('source', 'RSS')}）。",
            f"模型及定價：{top_model.get('name', 'Claude Fable 5.2')} 繼續領先（智能評分 {top_model.get('intelligence', 65.0)}），{sum(1 for m in models if m.get('livePrice'))}/{len(models)} 個模型已更新即時 API 價錢。",
            f"保安態勢：追蹤緊 {crits} 個嚴重漏洞同 {len(incidents)} 項 AI 保安警報，最新焦點係 {top_cve.get('id', 'CVE')}（{top_cve.get('platform', 'AI')}）。",
            "即時留意：OpenAI 將於 12 月 11 日停用 Custom GPTs、12 月 23 日下架 GPT-5.6；Gemini 3.8 Flash 1 月 1 日加價一倍。",
        ],
        "hkHighlight": f"香港有 {len(hk_incidents)} 項 HKCERT 即時保安警報，最新係「{hk_top.get('title', '12 月保安公告')[:60]}」，記得留意關鍵基礎設施條例 12/48 小時通報要求。",
    }

    return {
        "mode": "extractive-fallback",
        "reason": reason,
        "generatedUtc": now_utc,
        "riskLevel": "Elevated" if crits >= 3 else "Moderate",
        "headline": f"Daily AI Radar synced {len(news)} news stories, {len(models)} models, and {len(incidents)} security advisories.",
        "bullets": bullets,
        "hkSummary": hk_summary,
        "telegramCantonese": telegram_yue,
        "model": None,
        "usage": {"promptTokens": 0, "completionTokens": 0, "totalTokens": 0, "estimatedCostUsd": 0.0},
    }


def generate_daily_summary(data: dict[str, Any], now_utc: str, timeout: int, offline: bool) -> dict[str, Any]:
    if offline:
        return build_fallback_summary(data, now_utc, "offline mode")

    openrouter_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    openai_key = os.environ.get("OPENAI_API_KEY", "").strip()
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    custom_model = os.environ.get("AI_RADAR_MODEL", "").strip()

    if not (openrouter_key or openai_key or gemini_key):
        return build_fallback_summary(data, now_utc, "no API key configured (set OPENROUTER_API_KEY, OPENAI_API_KEY, or GEMINI_API_KEY)")

    # Build compact structured context (~1.7K tokens)
    top_news = [
        f"- [{n.get('date')}] ({n.get('source')}) {n.get('title')}: {n.get('summary', '')[:140]}"
        for n in data.get("news", [])[:12]
    ]
    top_cves = [
        f"- [{c.get('severity')}] {c.get('id')} ({c.get('platform')}): {c.get('title')}"
        for c in data.get("incidents", [])[:12]
    ]
    hk_notes = [
        f"- [{u.get('date')}] ({u.get('org')}) {u.get('title')}"
        for u in data.get("hkUpdates", [])[:6]
    ]
    top_models = [
        f"- {m.get('name')} ({m.get('provider')}): intel={m.get('intelligence')}, ${m.get('input')}/${m.get('output')} per 1M"
        for m in sorted(data.get("models", []), key=lambda x: x.get("intelligence", 0), reverse=True)[:8]
    ]
    prompt = (
        "You are an AI & cybersecurity intelligence analyst writing a crisp daily executive brief.\n"
        "Return ONLY valid JSON with keys:\n"
        '{"headline": string (<=140 chars, English), "riskLevel": "Moderate"|"Elevated"|"High", '
        '"bullets": [4 concise English strings covering (1) Models & Pricing, (2) Platforms & Agents, (3) Hong Kong (HKCERT) & Global (CISA KEV / AI) Security Incidents, (4) Immediate Action/Watch], '
        '"hkSummary": {"headline": string (<=140 chars, English, focused specifically on Hong Kong AI & Security), '
        '"bullets": [3 concise English strings covering (1) Latest HKCERT Security Reports, (2) HK AI Policy/Ecosystem Updates, (3) HK Regulatory/CII/PDPO Action]}, '
        '"telegramCantonese": {"headline": string (<=90 chars, natural Hong Kong Cantonese 廣東話繁體中文 executive headline), '
        '"bullets": [4 concise Hong Kong Cantonese 廣東話繁體中文 strings starting with "模型及定價：", "平台及代理：", "網絡安全：", "即時留意：", keeping technical terms/CVE IDs/model names in English], '
        '"hkHighlight": string (<=90 chars, natural Hong Kong Cantonese 廣東話繁體中文 summary of Hong Kong AI & HKCERT security)}}.\n\n'
        f"Date (UTC): {now_utc}\n\n"
        "LATEST NEWS:\n" + "\n".join(top_news) + "\n\n"
        "RECENT SECURITY ADVISORIES (HKCERT / CISA KEV / AI CVES):\n" + "\n".join(top_cves) + "\n\n"
        "HONG KONG AI & POLICY UPDATES:\n" + "\n".join(hk_notes) + "\n\n"
        "TOP TRACKED MODELS:\n" + "\n".join(top_models)
    )

    try:
        if openrouter_key:
            provider = "OpenRouter"
            model = custom_model or "openai/gpt-6-luna"
            url = "https://openrouter.ai/api/v1/chat/completions"
            headers = {
                "Authorization": f"Bearer {openrouter_key}",
                "Content-Type": "application/json",
                "HTTP-Referer": "https://github.com/dananam/ai-radar",
                "X-Title": "AI Radar Daily Brief",
                "User-Agent": USER_AGENT,
            }
            body = json.dumps({
                "model": model,
                "temperature": 0.2,
                "max_tokens": 1100,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "user", "content": prompt}],
            }).encode("utf-8")
            req = urllib.request.Request(url, data=body, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=max(timeout, 20)) as resp:
                res = json.loads(resp.read().decode("utf-8"))
            content = res["choices"][0]["message"]["content"]
            u = res.get("usage") or {}
            in_tok, out_tok = int(u.get("prompt_tokens", 0)), int(u.get("completion_tokens", 0))
        elif openai_key:
            provider = "OpenAI"
            model = custom_model or "gpt-6-luna"
            url = "https://api.openai.com/v1/chat/completions"
            headers = {
                "Authorization": f"Bearer {openai_key}",
                "Content-Type": "application/json",
                "User-Agent": USER_AGENT,
            }
            body = json.dumps({
                "model": model,
                "temperature": 0.2,
                "max_tokens": 1100,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "user", "content": prompt}],
            }).encode("utf-8")
            req = urllib.request.Request(url, data=body, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=max(timeout, 20)) as resp:
                res = json.loads(resp.read().decode("utf-8"))
            content = res["choices"][0]["message"]["content"]
            u = res.get("usage") or {}
            in_tok, out_tok = int(u.get("prompt_tokens", 0)), int(u.get("completion_tokens", 0))
        else:
            provider = "Google Gemini"
            model = custom_model or "gemini-3.5-flash-lite"
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{urllib.parse.quote(model)}:generateContent?key={urllib.parse.quote(gemini_key)}"
            headers = {"Content-Type": "application/json", "User-Agent": USER_AGENT}
            body = json.dumps({
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.2, "maxOutputTokens": 1500, "responseMimeType": "application/json"},
            }).encode("utf-8")
            req = urllib.request.Request(url, data=body, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=max(timeout, 25)) as resp:
                res = json.loads(resp.read().decode("utf-8"))
            content = res["candidates"][0]["content"]["parts"][0]["text"]
            u = res.get("usageMetadata") or {}
            in_tok, out_tok = int(u.get("promptTokenCount", 0)), int(u.get("candidatesTokenCount", 0))

        # Parse JSON response (strip markdown fences if present)
        clean_json = re.sub(r"^```(?:json)?\s*|\s*```$", "", content.strip())
        parsed = json.loads(clean_json)
        bullets = [str(b).strip() for b in parsed.get("bullets", []) if str(b).strip()][:5]
        if not bullets:
            raise ValueError("Empty bullets from LLM")

        fallback_all = build_fallback_summary(data, now_utc, "section-fallback")
        raw_hk = parsed.get("hkSummary") or {}
        hk_bullets = [str(b).strip() for b in raw_hk.get("bullets", []) if str(b).strip()][:4]
        fallback_hk = fallback_all["hkSummary"]
        hk_summary = {
            "headline": str(raw_hk.get("headline", "")).strip() or fallback_hk["headline"],
            "bullets": hk_bullets if hk_bullets else fallback_hk["bullets"],
        }

        raw_yue = parsed.get("telegramCantonese") or {}
        yue_bullets = [str(b).strip() for b in raw_yue.get("bullets", []) if str(b).strip()][:4]
        fallback_yue = fallback_all["telegramCantonese"]
        telegram_yue = {
            "headline": str(raw_yue.get("headline", "")).strip() or fallback_yue["headline"],
            "bullets": yue_bullets if yue_bullets else fallback_yue["bullets"],
            "hkHighlight": str(raw_yue.get("hkHighlight", "")).strip() or fallback_yue["hkHighlight"],
        }

        # Conservative cost estimate per 1M tokens
        if "flash-lite" in model.lower():
            rate_in, rate_out = (0.30, 2.50)
        elif "flash" in model.lower():
            rate_in, rate_out = (0.75, 3.75)
        else:
            rate_in, rate_out = (0.10, 0.50)
        est_cost = round((in_tok * rate_in + out_tok * rate_out) / 1_000_000, 6)

        return {
            "mode": "ai",
            "provider": provider,
            "model": model,
            "generatedUtc": now_utc,
            "riskLevel": parsed.get("riskLevel", "Elevated"),
            "headline": str(parsed.get("headline", "")).strip() or "Daily AI Executive Summary",
            "bullets": bullets,
            "hkSummary": hk_summary,
            "telegramCantonese": telegram_yue,
            "usage": {
                "promptTokens": in_tok,
                "completionTokens": out_tok,
                "totalTokens": in_tok + out_tok,
                "estimatedCostUsd": est_cost,
            },
        }
    except Exception as exc:
        return build_fallback_summary(data, now_utc, f"LLM call failed ({type(exc).__name__})")


def merge_and_build(offline: bool, timeout: int, extra_out: str | None) -> dict[str, Any]:
    data = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    live_sources: list[dict[str, Any]] = []
    live_news: list[dict[str, Any]] = []
    live_cves: list[dict[str, Any]] = []
    price_updates: dict[str, tuple[float, float]] = {}

    if not offline:
        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
            f_prices = pool.submit(fetch_openrouter_prices, timeout)
            f_nvd = pool.submit(fetch_nvd_ai_cves, timeout)
            f_kev = pool.submit(fetch_cisa_kev, timeout)
            f_hk = pool.submit(fetch_hkcert_advisories, timeout)
            f_rss = [pool.submit(fetch_rss_feed, feed, timeout) for feed in RSS_FEEDS]

            st_p, price_updates = f_prices.result()
            live_sources.append(st_p)

            st_n, nvd_cves = f_nvd.result()
            live_sources.append(st_n)

            st_k, kev_cves = f_kev.result()
            live_sources.append(st_k)

            st_h, hk_items = f_hk.result()
            live_sources.append(st_h)

            live_cves = hk_items + kev_cves + nvd_cves

            for fut in f_rss:
                st_r, items = fut.result()
                live_sources.append(st_r)
                live_news.extend(items)
    else:
        live_sources = [{"name": "Offline Build Mode", "ok": False, "count": 0, "status": "skipped (--offline)"}]

    # Apply live model price updates if returned
    for m in data.get("models", []):
        if m["id"] in price_updates:
            p_in, p_out = price_updates[m["id"]]
            m["input"] = p_in
            m["output"] = p_out
            m["livePrice"] = True

    # Deduplicate & prepend live news
    existing_titles = {n["title"].strip().lower() for n in data.get("news", [])}
    merged_news = []
    for item in sorted(live_news, key=lambda x: x.get("date", ""), reverse=True):
        key = item["title"].strip().lower()
        if key not in existing_titles:
            existing_titles.add(key)
            merged_news.append(item)
    data["news"] = (merged_news[:35] + data.get("news", []))[:45]

    # Deduplicate & prepend live CVEs
    existing_cve_ids = {c["id"].upper() for c in data.get("incidents", [])}
    merged_cves = []
    for cve in live_cves:
        if cve["id"].upper() not in existing_cve_ids:
            existing_cve_ids.add(cve["id"].upper())
            merged_cves.append(cve)
    data["incidents"] = merged_cves + data.get("incidents", [])

    now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    data["dailySummary"] = generate_daily_summary(data, now_utc, timeout, offline)
    data["meta"]["lastUpdatedUtc"] = now_utc
    data["meta"]["liveSources"] = live_sources
    data["meta"]["sourceMode"] = "live-merged" if any(s["ok"] for s in live_sources) else "curated-baseline"

    # Save JSON data
    DATA_OUT_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    # Inject safely into HTML template (escape </script> sequence)
    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    serialized = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    marker = "/*__RADAR_DATA__*/{}"
    if marker not in template:
        raise RuntimeError(f"Template missing placeholder marker: {marker}")
    rendered = template.replace(marker, serialized, 1)

    DIST_OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    DIST_OUT_PATH.write_text(rendered, encoding="utf-8")

    # Standalone browser build (GitHub Pages): inject clean light/dark semantic tokens
    standalone_css = """  <style id="standalone-theme">
    :root {
      color-scheme: light dark;
      --background: #f8fafc;
      --content: #f1f5f9;
      --card: #ffffff;
      --sidebar: #f8fafc;
      --border: #e2e8f0;
      --card-border: #e2e8f0;
      --foreground: #0f172a;
      --muted-foreground: #475569;
      --placeholder: #94a3b8;
      --code-foreground: #0f172a;
      --primary: #0f172a;
      --primary-foreground: #f8fafc;
      --secondary: #f1f5f9;
      --secondary-foreground: #1e293b;
      --accent: #f1f5f9;
      --link: #0284c7;
      --success: #15803d;
      --warning: #b45309;
      --error: #dc2626;
      --chart-1: #0284c7;
      --chart-2: #0d9488;
      --chart-3: #2563eb;
      --chart-4: #d97706;
      --chart-5: #059669;
      --chart-6: #4f46e5;
    }
    @media (prefers-color-scheme: dark) {
      :root {
        --background: #0b1120;
        --content: #111827;
        --card: #0f172a;
        --sidebar: #0b1120;
        --border: #1e293b;
        --card-border: #1e293b;
        --foreground: #f1f5f9;
        --muted-foreground: #94a3b8;
        --placeholder: #64748b;
        --code-foreground: #e2e8f0;
        --primary: #38bdf8;
        --primary-foreground: #082f49;
        --secondary: #1e293b;
        --secondary-foreground: #e2e8f0;
        --accent: #1e293b;
        --link: #38bdf8;
        --success: #4ade80;
        --warning: #fbbf24;
        --error: #f87171;
        --chart-1: #38bdf8;
        --chart-2: #2dd4bf;
        --chart-3: #60a5fa;
        --chart-4: #fbbf24;
        --chart-5: #34d399;
        --chart-6: #818cf8;
      }
    }
    body {
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
    }
  </style>
</head>"""
    pages_html = rendered.replace("</head>", standalone_css, 1)
    (DIST_OUT_PATH.parent / "index.html").write_text(pages_html, encoding="utf-8")
    (DIST_OUT_PATH.parent / "data.json").write_text(
        json.dumps(data, ensure_ascii=False), encoding="utf-8"
    )

    if extra_out:
        out_path = Path(extra_out).expanduser().resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered, encoding="utf-8")

    tg_status = {"sent": False, "status": "offline"} if offline else send_telegram_update(data, timeout)

    return {
        "updatedUtc": now_utc,
        "mode": data["meta"]["sourceMode"],
        "models": len(data["models"]),
        "news": len(data["news"]),
        "incidents": len(data["incidents"]),
        "sources": live_sources,
        "telegram": tg_status,
        "distPath": str(DIST_OUT_PATH),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch live AI updates and rebuild the AI Radar dashboard.")
    parser.add_argument("--offline", action="store_true", help="Skip network calls and rebuild from baseline_data.json.")
    parser.add_argument("--timeout", type=int, default=8, help="HTTP timeout per source in seconds (default: 8).")
    parser.add_argument("--out", type=str, default=None, help="Optional extra path to copy rendered HTML dashboard.")
    parser.add_argument("--no-telegram", action="store_true", help="Skip sending Telegram notification.")
    args = parser.parse_args()

    if args.no_telegram:
        os.environ["SKIP_TELEGRAM"] = "1"

    summary = merge_and_build(offline=args.offline, timeout=args.timeout, extra_out=args.out)
    print(f"AI Radar build complete ({summary['mode']}) at {summary['updatedUtc']}")
    print(f"  Models: {summary['models']} | News: {summary['news']} | Security Advisories: {summary['incidents']}")
    for s in summary["sources"]:
        mark = "OK" if s["ok"] else "--"
        print(f"  [{mark}] {s['name']}: {s['count']} items ({s['status']})")
    print(f"  Telegram: {summary['telegram']['status']}")
    print(f"  Output HTML: {summary['distPath']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
