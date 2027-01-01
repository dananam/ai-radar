/**
 * AI & Cyber Security Radar — 24/7 Serverless Telegram Q&A Bot (Cloudflare Worker)
 *
 * Free tier: 100,000 requests/day on Cloudflare Workers (always-on, zero server maintenance).
 *
 * Secrets to set via `wrangler secret put` or Cloudflare Dashboard:
 *   - TELEGRAM_BOT_TOKEN
 *   - GEMINI_API_KEY
 *   - ALLOWED_CHAT_ID   (optional: restrict replies to your own Telegram chat ID)
 *   - WEBHOOK_SECRET    (optional: secret token verified via X-Telegram-Bot-Api-Secret-Token)
 */

import { evaluateHktScheduleGuard } from "./hk_schedule_guard.mjs";

const DEFAULT_DATA_URL = "https://dananam.github.io/ai-radar/data.json";
const DEFAULT_MODEL = "gemini-3.5-flash-lite";

function escHtml(s) {
  return String(s || "").replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));
}

async function sendTelegram(token, chatId, text, parseMode = null) {
  const payload = { chat_id: chatId, text: text.slice(0, 4000), disable_web_page_preview: true };
  if (parseMode) payload.parse_mode = parseMode;
  await fetch(`https://api.telegram.org/bot${token}/sendMessage`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

function buildContext(data) {
  const meta = data.meta || {};
  const brief = data.dailySummary || {};
  const models = (data.models || [])
    .map(
      (m) =>
        `- ${m.name} (${m.provider}, ${m.tier}${m.openWeight ? ", Open " + (m.license || "") : ""}): intel=${m.intelligence}, $${m.input}/$${m.output} per 1M, ctx=${m.contextK}K | ${(m.abilities || "").slice(0, 120)}`
    )
    .join("\n");
  const platforms = (data.platformUpdates || [])
    .map((u) => `- [${u.platform} | ${u.date}] ${u.title}: ${(u.summary || "").slice(0, 150)}`)
    .join("\n");
  const news = (data.news || [])
    .slice(0, 25)
    .map((n) => `- [${n.date} | ${n.source}] ${n.title}: ${(n.summary || "").slice(0, 140)} (${n.url || ""})`)
    .join("\n");
  const incidents = (data.incidents || [])
    .slice(0, 30)
    .map(
      (i) =>
        `- [${i.severity} | ${i.platform} | ${i.date}] ${i.id} - ${i.title}: ${(i.summary || "").slice(0, 140)} | Action: ${(i.action || "").slice(0, 110)}`
    )
    .join("\n");
  const deadlines = (data.deadlines || []).map((d) => `- ${d.date} (${d.vendor}): ${d.text}`).join("\n");

  return [
    `LAST UPDATED (UTC): ${meta.lastUpdatedUtc || "unknown"}`,
    `DAILY BRIEF: ${brief.headline || ""}`,
    (brief.bullets || []).map((b) => `- ${b}`).join("\n"),
    `MODELS & LIVE PRICING:\n${models}`,
    `PLATFORM UPDATES:\n${platforms}`,
    `LATEST AI NEWS:\n${news}`,
    `SECURITY INCIDENTS (HKCERT / CISA KEV / AI CVES):\n${incidents}`,
    `UPCOMING DEADLINES:\n${deadlines}`,
  ].join("\n\n");
}

function handleCommand(text, data) {
  const cmd = text.split(/\s+/)[0].split("@")[0].toLowerCase();
  if (cmd === "/start" || cmd === "/help") {
    return (
      "📡 <b>AI 及網絡安全雷達助手</b>\n\n" +
      "隨時用廣東話問我今日最新 AI 模型、價錢、Copilot/Gemini/Grok 更新，或者香港同全球網絡安全警報！\n\n" +
      "<b>快捷指令：</b>\n" +
      "/brief — 今日 AI 重點簡報（廣東話）\n" +
      "/hk — 最新香港 (HKCERT) 保安警報\n" +
      "/kev — 最新全球已遭利用漏洞 (CISA KEV)\n" +
      "/models — 熱門 AI 模型及即時 API 價錢\n\n" +
      "<b>試下咁問我：</b>\n" +
      "• <i>今日香港有咩網絡安全警報？</i>\n" +
      "• <i>邊個 AI 模型性價比最高？</i>\n" +
      "• <i>Microsoft Copilot 或者 MCP 最近有冇高危漏洞？</i>"
    );
  }
  if (cmd === "/brief") {
    const b = data.dailySummary || {};
    const yue = b.telegramCantonese || {};
    const riskMap = { High: "高風險 🔴", Elevated: "偏高 🟠", Moderate: "中等 🟡" };
    const riskZh = riskMap[b.riskLevel] || b.riskLevel || "偏高 🟠";
    const headline = yue.headline || b.headline || "今日 AI 重點簡報";
    const bullets = (yue.bullets && yue.bullets.length ? yue.bullets : b.bullets) || [];
    const lines = [
      `<b>🧠 ${escHtml(headline)}</b>`,
      `<i>風險級別：${escHtml(riskZh)}</i>`,
      "",
      ...bullets.map((x) => `• ${escHtml(x)}`),
    ];
    if (yue.hkHighlight) {
      lines.push("", `<b>🇭🇰 香港重點：</b>${escHtml(yue.hkHighlight)}`);
    }
    lines.push('\n🔗 <a href="https://dananam.github.io/ai-radar/">打開即時儀表板</a>');
    return lines.join("\n");
  }
  if (cmd === "/hk") {
    const items = (data.incidents || []).filter((i) => i.platform === "Hong Kong (HKCERT)").slice(0, 6);
    if (!items.length) return "暫時未搵到香港 (HKCERT) 保安警報。";
    return ["<b>🇭🇰 最新香港 (HKCERT) 保安警報</b>", "", ...items.map((i) => `• <b>[${escHtml(i.severity)}]</b> (${escHtml(i.date)}) ${escHtml(i.title)}`)].join("\n");
  }
  if (cmd === "/kev") {
    const items = (data.incidents || []).filter((i) => i.platform === "Global (CISA KEV)").slice(0, 6);
    if (!items.length) return "暫時未搵到 CISA KEV 警報。";
    return ["<b>🌍 最新全球已遭利用高危漏洞 (CISA KEV)</b>", "", ...items.map((i) => `• <b>${escHtml(i.id)}</b> (${escHtml(i.date)}) ${escHtml(i.title)}`)].join("\n");
  }
  if (cmd === "/models") {
    const top = [...(data.models || [])].sort((a, b) => (b.intelligence || 0) - (a.intelligence || 0)).slice(0, 8);
    return ["<b>🤖 熱門 AI 模型及即時 API 價錢 ($/1M)</b>", "", ...top.map((m) => `• <b>${escHtml(m.name)}</b> — 智能 ${m.intelligence} | 輸入 $${m.input} / 輸出 $${m.output}`)].join("\n");
  }
  return null;
}

async function askGemini(question, data, env) {
  const model = env.GEMINI_MODEL || DEFAULT_MODEL;
  const prompt =
    "You are the AI & Cyber Security Radar Telegram assistant. Reply in natural Hong Kong Cantonese (廣東話繁體中文), keeping technical terms (model names, CVE IDs, HKCERT, CISA KEV, USD prices) clear in English where appropriate. " +
    "Answer concisely and accurately using ONLY the live radar data below. Use plain text or simple bullets (no Markdown tables). Keep under 1,600 characters.\n\n" +
    `=== LIVE RADAR DATA ===\n${buildContext(data)}\n\n=== USER QUESTION ===\n${question}`;

  const url = `https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(model)}:generateContent?key=${encodeURIComponent(env.GEMINI_API_KEY)}`;
  const resp = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      contents: [{ parts: [{ text: prompt }] }],
      generationConfig: { temperature: 0.25, maxOutputTokens: 700 },
    }),
  });
  if (!resp.ok) throw new Error(`Gemini HTTP ${resp.status}`);
  const json = await resp.json();
  return json.candidates?.[0]?.content?.parts?.[0]?.text?.trim() || "暫時生成唔到回覆，請遲啲再試。";
}

async function dispatchRadarWorkflow(env, triggerSource = "manual") {
  if (!env.GITHUB_PAT) {
    return { dispatched: false, status: 200, reason: "GITHUB_PAT not configured" };
  }
  const ghResp = await fetch(
    "https://api.github.com/repos/dananam/ai-radar/actions/workflows/update-radar.yml/dispatches",
    {
      method: "POST",
      headers: {
        "Authorization": `Bearer ${env.GITHUB_PAT}`,
        "Accept": "application/vnd.github+json",
        "User-Agent": "AIRadarWorker/1.0",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        ref: "main",
        inputs: {
          trigger_source: triggerSource,
        },
      }),
    }
  );
  return { dispatched: ghResp.ok, status: ghResp.status, triggerSource };
}

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(
      (async () => {
        const now = event?.scheduledTime ? new Date(event.scheduledTime) : new Date();
        const guard = await evaluateHktScheduleGuard(now);
        if (!guard.shouldRun) {
          console.log(
            JSON.stringify({
              event: "scheduled_radar_skip",
              cron: event?.cron || null,
              ...guard,
            })
          );
          return;
        }

        const res = await dispatchRadarWorkflow(env, "scheduled");
        if (!res.dispatched) {
          console.error(
            JSON.stringify({
              event: "scheduled_radar_dispatch_failed",
              cron: event?.cron || null,
              guard,
              result: res,
            })
          );
        } else {
          console.log(
            JSON.stringify({
              event: "scheduled_radar_dispatch_succeeded",
              cron: event?.cron || null,
              guard,
              status: res.status,
            })
          );
        }
      })()
    );
  },

  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    if (request.method === "GET") {
      if (env.ASSETS) return env.ASSETS.fetch(request);
      return new Response("AI Radar Telegram Bot Worker is running.", { status: 200 });
    }
    if (request.method === "POST" && url.pathname === "/api/refresh") {
      const res = await dispatchRadarWorkflow(env, "manual");
      const httpStatus = res.reason ? 200 : res.dispatched ? 200 : 502;
      return new Response(JSON.stringify(res), {
        status: httpStatus,
        headers: { "Content-Type": "application/json" },
      });
    }
    if (request.method !== "POST") {
      return new Response("Method not allowed", { status: 405 });
    }
    if (env.WEBHOOK_SECRET) {
      const hdr = request.headers.get("X-Telegram-Bot-Api-Secret-Token");
      if (hdr !== env.WEBHOOK_SECRET) return new Response("Unauthorized", { status: 401 });
    }

    const update = await request.json();
    const msg = update?.message;
    const chatId = msg?.chat?.id ? String(msg.chat.id) : null;
    const text = (msg?.text || "").trim();

    if (!chatId || !text) return new Response("OK", { status: 200 });
    if (env.ALLOWED_CHAT_ID && chatId !== String(env.ALLOWED_CHAT_ID).trim()) {
      return new Response("OK", { status: 200 });
    }

    ctx.waitUntil(
      (async () => {
        try {
          const dataResp = await fetch(env.RADAR_DATA_URL || DEFAULT_DATA_URL, { cf: { cacheTtl: 300 } });
          const data = await dataResp.json();
          const cmdReply = text.startsWith("/") ? handleCommand(text, data) : null;
          if (cmdReply) {
            await sendTelegram(env.TELEGRAM_BOT_TOKEN, chatId, cmdReply, "HTML");
          } else {
            await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/sendChatAction`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ chat_id: chatId, action: "typing" }),
            });
            const answer = await askGemini(text, data, env);
            await sendTelegram(env.TELEGRAM_BOT_TOKEN, chatId, answer);
          }
        } catch (err) {
          await sendTelegram(env.TELEGRAM_BOT_TOKEN, chatId, `Error answering your question: ${err.message}`);
        }
      })()
    );

    return new Response("OK", { status: 200 });
  },
};

// redeploy trigger 2026-12-29
