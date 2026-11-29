"use client";
import React, { useEffect, useState } from "react";

type Props = { onLaunch: () => void; loading?: boolean };
type Phase = "idle" | "user" | "tool" | "ai";
type Health = { state: "warming" | "ready" | "offline"; ms?: number };

const AGENT_URL =
  process.env.NEXT_PUBLIC_AGENT_HTTP_URL ||
  "https://voicebank-agent.livelyhill-10964d4e.centralindia.azurecontainerapps.io";

const EXCHANGES = [
  {
    lang: "मराठी",
    user: "माझ्या account मध्ये किती balance आहे?",
    tool: "get_account_balance",
    ms: 370,
    ai: "तुमच्या savings account मध्ये ₹40,500 balance आहे.",
  },
  {
    lang: "हिन्दी",
    user: "मेरा home loan EMI कितना है?",
    tool: "get_loan_details",
    ms: 325,
    ai: "आपके home loan की EMI ₹21,696 है।",
  },
  {
    lang: "English",
    user: "Show my Zomato transactions.",
    tool: "get_recent_transactions",
    ms: 319,
    ai: "Three Zomato debits of ₹1,500 each, most recent first.",
  },
];

const SERVICES = [
  {
    name: "Account balance",
    en: "What is my savings account balance?",
    hi: "मेरा savings balance कितना है?",
    mr: "माझ्या account मध्ये किती balance आहे?",
    tool: "get_account_balance",
  },
  {
    name: "Home loan EMI",
    en: "What is my home loan EMI?",
    hi: "मेरा home loan EMI कितना है?",
    mr: "माझ्या होम लोनचा EMI किती आहे?",
    tool: "get_loan_details",
  },
  {
    name: "Recent transactions",
    en: "Show my recent transactions.",
    hi: "मेरे हाल के ट्रांजेक्शन दिखाओ।",
    mr: "माझे शेवटचे ३ व्यवहार सांग.",
    tool: "get_recent_transactions",
  },
  {
    name: "Fixed deposit",
    en: "Tell me about my fixed deposit.",
    hi: "मेरी FD की जानकारी बताओ।",
    mr: "माझ्या FD ची माहिती सांग.",
    tool: "get_fd_details",
  },
];

const STEPS = [
  ["1. Speak", "The browser streams your voice as 16 kHz audio to the agent."],
  ["2. Understand", "Google ADK and Gemini Live work out what you asked, in any of the three languages."],
  ["3. Fetch", "The agent calls a tool on the Azure MCP server, which reads the Neon PostgreSQL database."],
  ["4. Reply", "The answer is spoken back in your language and shown in the conversation panel."],
];

const SECURITY = [
  ["Identity", "The signed-in customer's id is injected on the server, so a tool call cannot name another customer."],
  ["Account check", "Balances are shared only after the customer confirms the last digits of the account."],
  ["Precision", "Amounts are stored as NUMERIC(14,2), never as floating point."],
  ["Audit", "Every tool call writes a log row with the tool name, status and latency."],
  ["No fund transfer", "The assistant cannot deposit, withdraw or move money. It points the customer to a branch or the app."],
];

const TH = "border border-[#0B2A5B] bg-[#DCE7F7] px-3 py-2 text-left text-[14px] font-bold text-[#0B2A5B]";
const TD = "border border-[#8FA5C6] px-3 py-2 align-top text-[14px] text-[#111827]";
const PANEL = "border-2 border-[#0B2A5B] bg-white";
const PANEL_HEAD = "bg-[#0B2A5B] px-4 py-2 text-[15px] font-bold text-white";

export default function Landing({ onLaunch, loading }: Props) {
  const [idx, setIdx] = useState(0);
  const [phase, setPhase] = useState<Phase>("idle");
  const [health, setHealth] = useState<Health>({ state: "warming" });

  useEffect(() => {
    const t0 = performance.now();
    const ctrl = new AbortController();
    const to = setTimeout(() => ctrl.abort(), 90000);
    fetch(`${AGENT_URL}/health`, { mode: "no-cors", signal: ctrl.signal })
      .then(() => setHealth({ state: "ready", ms: Math.round(performance.now() - t0) }))
      .catch(() => {
        if (!ctrl.signal.aborted) setHealth({ state: "offline" });
      })
      .finally(() => clearTimeout(to));
    return () => {
      ctrl.abort();
      clearTimeout(to);
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    const timers: ReturnType<typeof setTimeout>[] = [];
    const go = (i: number) => {
      if (cancelled) return;
      setIdx(i);
      setPhase("user");
      timers.push(setTimeout(() => setPhase("tool"), 2300));
      timers.push(setTimeout(() => setPhase("ai"), 3400));
      timers.push(setTimeout(() => setPhase("idle"), 6200));
      timers.push(setTimeout(() => go((i + 1) % EXCHANGES.length), 7000));
    };
    timers.push(setTimeout(() => go(0), 1000));
    return () => {
      cancelled = true;
      timers.forEach(clearTimeout);
    };
  }, []);

  const ex = EXCHANGES[idx];
  const dot = health.state === "ready" ? "#0B7A45" : health.state === "offline" ? "#B42318" : "#9CA3AF";
  const healthText =
    health.state === "ready"
      ? `Service online · ${health.ms} ms`
      : health.state === "offline"
      ? "Service offline"
      : "Connecting to service… first request can take up to 30 s";

  return (
    <div className="vbl min-h-screen bg-[#EEF2F8] text-[#111827]">
      <style>{`
        .vbl{font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:1.45}
        .vbl .tn{font-variant-numeric:tabular-nums}
        .vbl .pulse{animation:vbl-pulse 2s infinite}
        .vbl .step{opacity:.35;transition:opacity .3s}
        .vbl .step.on{opacity:1}
        @keyframes vbl-pulse{0%{box-shadow:0 0 0 0 rgba(11,122,69,.5)}70%{box-shadow:0 0 0 7px rgba(11,122,69,0)}100%{box-shadow:0 0 0 0 rgba(11,122,69,0)}}
        @media (prefers-reduced-motion: reduce){.vbl *{animation:none!important;transition:none!important}}
      `}</style>

      <div className="border-b border-[#8FA5C6] bg-white">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-2 px-4 py-1.5 text-[12px] font-semibold text-[#374151] sm:px-6">
          <span>Demo environment · no real accounts or money</span>
          <span className="inline-flex items-center gap-2" aria-live="polite">
            <i
              className={`inline-block h-2 w-2 rounded-full ${health.state === "ready" ? "pulse" : ""}`}
              style={{ background: dot }}
            />
            {healthText}
          </span>
        </div>
      </div>

      <header className="border-b-4 border-[#F2A900] bg-[#0B2A5B] text-white">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="flex h-11 w-11 items-center justify-center border-2 border-white bg-white text-[22px] font-bold text-[#0B2A5B]">
              V
            </div>
            <div>
              <p className="text-[22px] font-bold leading-tight">VoiceBank</p>
              <p className="text-[12px] font-semibold leading-tight text-white/80">सहायक | Net Banking</p>
            </div>
          </div>
          <button
            onClick={onLaunch}
            disabled={loading}
            className="h-10 border-2 border-white bg-[#0B4FB3] px-5 text-[14px] font-bold text-white hover:bg-[#0A3F8F] disabled:opacity-60"
          >
            {loading ? "Opening…" : "Login to Demo"}
          </button>
        </div>
        <nav className="bg-[#0B4FB3]">
          <div className="mx-auto flex max-w-7xl flex-wrap px-4 sm:px-6">
            {[
              ["Voice banking", "#services"],
              ["How it works", "#how"],
              ["Security", "#security"],
            ].map(([label, href]) => (
              <a key={href} href={href} className="border-r border-white/30 px-5 py-2.5 text-[14px] font-bold text-white hover:bg-[#0A3F8F]">
                {label}
              </a>
            ))}
          </div>
        </nav>
      </header>

      <section className="bg-[#0B4FB3] text-white">
        <div className="mx-auto grid max-w-7xl gap-8 px-4 py-10 sm:px-6 lg:grid-cols-12">
          <div className="lg:col-span-6">
            <p className="text-[13px] font-bold">English · हिन्दी · मराठी</p>
            <h1 className="mt-3 text-[34px] font-bold leading-tight sm:text-[42px]">Bank by voice, in the language you speak.</h1>
            <p className="mt-4 max-w-xl text-[16px] leading-relaxed text-white/90">
              Ask about your balance, loans, deposits and transactions. Every figure is read from the bank database
              through secure tools, never guessed by the assistant.
            </p>
            <div className="mt-6 flex flex-wrap items-center gap-4">
              <button
                onClick={onLaunch}
                disabled={loading}
                className="h-12 border-2 border-[#F2A900] bg-[#F2A900] px-7 text-[15px] font-bold text-[#0B2A5B] hover:bg-white disabled:opacity-60"
              >
                {loading ? "Opening…" : "Open Demo Dashboard"}
              </button>
              <span className="text-[13px] font-semibold text-white/85">No sign-up · demo data only</span>
            </div>
          </div>

          <div className="lg:col-span-6">
            <div className={PANEL}>
              <div className={`${PANEL_HEAD} flex items-center justify-between`}>
                <span>Talk to Sahayak</span>
                <span className="border border-white/60 px-2 py-0.5 text-[12px] font-semibold">{ex.lang} · sample</span>
              </div>
              <div className="space-y-3 p-4 text-[#111827]">
                <div className={`step ${phase !== "idle" ? "on" : ""}`}>
                  <p className="text-[12px] font-bold text-[#0B2A5B]">Customer</p>
                  <p className="mt-1 border-2 border-[#0B2A5B] bg-[#0B4FB3] px-3 py-2 text-[15px] text-white">{ex.user}</p>
                </div>
                <div className={`step ${phase === "tool" || phase === "ai" ? "on" : ""}`}>
                  <p className="text-[12px] font-bold text-[#0B2A5B]">Bank system</p>
                  <p className="tn mt-1 border border-[#8FA5C6] bg-[#F7F9FC] px-3 py-2 text-[13px] font-semibold">
                    {ex.tool} · <span className="text-[#0B7A45]">{ex.ms} ms</span>
                  </p>
                </div>
                <div className={`step ${phase === "ai" ? "on" : ""}`}>
                  <p className="text-[12px] font-bold text-[#0B2A5B]">Sahayak</p>
                  <p className="mt-1 border-2 border-[#8FA5C6] bg-white px-3 py-2 text-[15px]">{ex.ai}</p>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      <main className="mx-auto max-w-7xl space-y-8 px-4 py-8 sm:px-6">
        <section id="services" className={PANEL}>
          <div className={PANEL_HEAD}>What you can ask Sahayak</div>
          <div className="overflow-x-auto">
            <table className="w-full border-collapse">
              <thead>
                <tr>
                  <th className={TH}>Service</th>
                  <th className={TH}>English</th>
                  <th className={TH}>हिन्दी</th>
                  <th className={TH}>मराठी</th>
                  <th className={TH}>Bank tool</th>
                </tr>
              </thead>
              <tbody>
                {SERVICES.map((s) => (
                  <tr key={s.name}>
                    <td className={`${TD} font-bold`}>{s.name}</td>
                    <td className={TD}>{s.en}</td>
                    <td className={TD}>{s.hi}</td>
                    <td className={TD}>{s.mr}</td>
                    <td className={`${TD} text-[13px] font-semibold text-[#0B4FB3]`}>{s.tool}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section id="how" className={PANEL}>
          <div className={PANEL_HEAD}>How it works</div>
          <div className="overflow-x-auto">
            <table className="w-full border-collapse">
              <thead>
                <tr>
                  {STEPS.map(([t]) => (
                    <th key={t} className={TH}>
                      {t}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                <tr>
                  {STEPS.map(([t, d]) => (
                    <td key={t} className={TD}>
                      {d}
                    </td>
                  ))}
                </tr>
              </tbody>
            </table>
          </div>
        </section>

        <section id="security" className={PANEL}>
          <div className={PANEL_HEAD}>Security and controls</div>
          <div className="overflow-x-auto">
            <table className="w-full border-collapse">
              <thead>
                <tr>
                  <th className={`${TH} w-48`}>Control</th>
                  <th className={TH}>How it works</th>
                </tr>
              </thead>
              <tbody>
                {SECURITY.map(([k, v]) => (
                  <tr key={k}>
                    <td className={`${TD} font-bold`}>{k}</td>
                    <td className={TD}>{v}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section className={`${PANEL} flex flex-wrap items-center justify-between gap-4 p-6`}>
          <div>
            <h2 className="text-[20px] font-bold text-[#0B2A5B]">See it answer in your language.</h2>
            <p className="mt-1 text-[14px] text-[#374151]">Opens the live dashboard with demo data.</p>
          </div>
          <button
            onClick={onLaunch}
            disabled={loading}
            className="h-11 border-2 border-[#0B2A5B] bg-[#0B4FB3] px-6 text-[15px] font-bold text-white hover:bg-[#0B2A5B] disabled:opacity-60"
          >
            {loading ? "Opening…" : "Open Demo Dashboard"}
          </button>
        </section>
      </main>

      <footer className="border-t-4 border-[#F2A900] bg-[#0B2A5B] text-white">
        <div className="mx-auto max-w-7xl px-4 py-5 text-[13px] sm:px-6">
          <p className="font-bold">VoiceBank सहायक</p>
          <p className="mt-1 text-white/80">Google ADK · Gemini Live · Azure Container Apps · MCP · Neon PostgreSQL</p>
          <p className="mt-1 text-white/80">Demonstration project. Not a real bank. No real money or customer data.</p>
        </div>
      </footer>
    </div>
  );
}