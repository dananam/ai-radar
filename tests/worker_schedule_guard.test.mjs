import assert from "node:assert/strict";
import test from "node:test";

import {
  evaluateHktScheduleGuard,
  getHktDateInfo,
  parse1823Holidays,
} from "../cloudflare-worker/hk_schedule_guard.mjs";
import worker from "../cloudflare-worker/worker.js";

const SAMPLE_1823_JSON =
  "\uFEFF" +
  JSON.stringify({
    vcalendar: [
      {
        vevent: [
          {
            dtstart: ["20270101", { value: "DATE" }],
            dtend: ["20270102", { value: "DATE" }],
            summary: "The first day of January",
          },
          {
            dtstart: ["20270329", { value: "DATE" }],
            dtend: ["20270330", { value: "DATE" }],
            summary: "Easter Monday",
          },
        ],
      },
    ],
  });

test("getHktDateInfo converts UTC timestamps cleanly to HKT calendar date", () => {
  // 2027-01-01 16:30 UTC is 2027-01-02 00:30 HKT (Saturday)
  const satHkt = getHktDateInfo(new Date("2027-01-01T16:30:00Z"));
  assert.equal(satHkt.hktDate, "2027-01-02");
  assert.equal(satHkt.weekday, "Sat");
  assert.equal(satHkt.isWeekend, true);

  // 2027-01-04 01:00 UTC is 2027-01-04 09:00 HKT (Monday)
  const monHkt = getHktDateInfo(new Date("2027-01-04T01:00:00Z"));
  assert.equal(monHkt.hktDate, "2027-01-04");
  assert.equal(monHkt.weekday, "Mon");
  assert.equal(monHkt.isWeekend, false);
});

test("parse1823Holidays strips UTF-8 BOM and parses dtstart/dtend", () => {
  const { holidays, years } = parse1823Holidays(SAMPLE_1823_JSON);
  assert.equal(holidays["2027-01-01"], "The first day of January");
  assert.equal(holidays["2027-03-29"], "Easter Monday");
  assert.equal(years.has(2027), true);
});

test("evaluateHktScheduleGuard skips Saturday/Sunday without calling fetch", async () => {
  let called = false;
  const fakeFetch = async () => {
    called = true;
    throw new Error("should not be called on weekend");
  };
  // 2027-01-02 01:00 UTC -> 09:00 HKT Saturday
  const res = await evaluateHktScheduleGuard(new Date("2027-01-02T01:00:00Z"), fakeFetch);
  assert.equal(called, false);
  assert.equal(res.shouldRun, false);
  assert.equal(res.reason, "weekend");
});

test("evaluateHktScheduleGuard skips HK public holiday from live 1823 feed", async () => {
  const fakeFetch = async () => new Response(SAMPLE_1823_JSON, { status: 200 });
  // 2027-01-01 01:00 UTC -> 09:00 HKT Friday (New Year's Day)
  const res = await evaluateHktScheduleGuard(new Date("2027-01-01T01:00:00Z"), fakeFetch);
  assert.equal(res.shouldRun, false);
  assert.equal(res.reason, "hk_public_holiday");
  assert.equal(res.holidayName, "The first day of January");
  assert.equal(res.holidaySource, "1823_live");
});

test("evaluateHktScheduleGuard falls back to GovHK table when 1823 fails", async () => {
  const failingFetch = async () => {
    throw new Error("network down");
  };
  // 2027-07-01 01:00 UTC -> 09:00 HKT Thursday (HKSAR Establishment Day)
  const res = await evaluateHktScheduleGuard(new Date("2027-07-01T01:00:00Z"), failingFetch);
  assert.equal(res.shouldRun, false);
  assert.equal(res.reason, "hk_public_holiday");
  assert.equal(res.holidaySource, "govhk_fallback");
  assert.match(res.holidayName, /Establishment Day/);
});

test("evaluateHktScheduleGuard allows normal HKT working days", async () => {
  const fakeFetch = async () => new Response(SAMPLE_1823_JSON, { status: 200 });
  // 2027-01-04 01:00 UTC -> 09:00 HKT Monday
  const res = await evaluateHktScheduleGuard(new Date("2027-01-04T01:00:00Z"), fakeFetch);
  assert.equal(res.shouldRun, true);
  assert.equal(res.reason, "working_day");
  assert.equal(res.hktDate, "2027-01-04");
});

test("worker.scheduled skips GitHub dispatch on HK public holiday", async () => {
  const originalFetch = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (url, opts) => {
    calls.push({ url: String(url), opts });
    if (String(url).includes("1823.gov.hk")) {
      return new Response(SAMPLE_1823_JSON, { status: 200 });
    }
    return new Response(null, { status: 204 });
  };
  try {
    const tasks = [];
    await worker.scheduled(
      { cron: "0 1,4,6,8 * * MON-FRI", scheduledTime: Date.parse("2027-01-01T01:00:00Z") },
      { GITHUB_PAT: "test-token" },
      { waitUntil: (p) => tasks.push(p) }
    );
    await Promise.all(tasks);
    assert.equal(calls.filter((c) => c.url.includes("api.github.com")).length, 0);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("worker.scheduled dispatches workflow with trigger_source=scheduled on HKT working day", async () => {
  const originalFetch = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (url, opts) => {
    calls.push({ url: String(url), opts });
    if (String(url).includes("1823.gov.hk")) {
      return new Response(SAMPLE_1823_JSON, { status: 200 });
    }
    return new Response(null, { status: 204 });
  };
  try {
    const tasks = [];
    await worker.scheduled(
      { cron: "0 1,4,6,8 * * MON-FRI", scheduledTime: Date.parse("2027-01-04T01:00:00Z") },
      { GITHUB_PAT: "test-token" },
      { waitUntil: (p) => tasks.push(p) }
    );
    await Promise.all(tasks);
    const ghCalls = calls.filter((c) => c.url.includes("api.github.com"));
    assert.equal(ghCalls.length, 1);
    const body = JSON.parse(ghCalls[0].opts.body);
    assert.equal(body.ref, "main");
    assert.equal(body.inputs.trigger_source, "scheduled");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("worker.fetch POST /api/refresh dispatches with trigger_source=manual without holiday block", async () => {
  const originalFetch = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (url, opts) => {
    calls.push({ url: String(url), opts });
    return new Response(null, { status: 204 });
  };
  try {
    const resp = await worker.fetch(
      new Request("https://ai-radar.example.com/api/refresh", { method: "POST" }),
      { GITHUB_PAT: "test-token" },
      { waitUntil: () => {} }
    );
    assert.equal(resp.status, 200);
    const json = await resp.json();
    assert.equal(json.dispatched, true);
    assert.equal(json.triggerSource, "manual");
    const ghCalls = calls.filter((c) => c.url.includes("api.github.com"));
    assert.equal(ghCalls.length, 1);
    assert.equal(JSON.parse(ghCalls[0].opts.body).inputs.trigger_source, "manual");
  } finally {
    globalThis.fetch = originalFetch;
  }
});
