"use client";
import React, { useEffect, useRef, useState } from "react";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";

type Props = { onLaunch: () => void; loading?: boolean };
type Phase = "idle" | "user" | "tool" | "ai";
type Health = { state: "warming" | "ready" | "offline"; ms?: number };

const AGENT_URL =
  process.env.NEXT_PUBLIC_AGENT_HTTP_URL ||
  "https://voicebank-agent.livelyhill-10964d4e.centralindia.azurecontainerapps.io";

// Scripted sample conversation. Latencies are typical tool-call times seen in the dashboard sync (~320-370 ms).
const EXCHANGES = [
  {
    lang: "मराठी",
    user: "माझ्या account मध्ये किती balance आहे?",
    tool: "get_account_balance()",
    ms: 370,
    val: "₹40,500.00",
    ai: "तुमच्या savings account मध्ये ₹40,500 balance आहे.",
  },
  {
    lang: "हिन्दी",
    user: "मेरा home loan EMI कितना है?",
    tool: "get_loan_details()",
    ms: 325,
    val: "EMI ₹21,696.00",
    ai: "आपके home loan की EMI ₹21,696 है।",
  },
  {
    lang: "English",
    user: "Show my Zomato transactions.",
    tool: "get_recent_transactions()",
    ms: 319,
    val: "3 × ₹1,500.00",
    ai: "Three Zomato debits of ₹1,500 each, most recent first.",
  },
];

const TABS = [
  {
    key: "mr",
    label: "मराठी",
    query: "माझ्या होम लोनचा EMI किती आहे?",
    payload: `{
  "tool": "get_loan_details",
  "args": {},
  "result": {
    "loan_type": "home",
    "emi": "21696.00",
    "currency": "INR"
  }
}`,
    reply: "तुमच्या होम लोनचा EMI ₹21,696 आहे.",
  },
  {
    key: "hi",
    label: "हिन्दी",
    query: "मेरा savings balance कितना है?",
    payload: `{
  "tool": "get_account_balance",
  "args": {},
  "result": {
    "account_type": "savings",
    "balance": "40500.00",
    "currency": "INR"
  }
}`,
    reply: "आपके savings account में ₹40,500 हैं।",
  },
  {
    key: "en",
    label: "English",
    query: "What is my savings account balance?",
    payload: `{
  "tool": "get_account_balance",
  "args": {},
  "result": {
    "account_type": "savings",
    "balance": "40500.00",
    "currency": "INR"
  }
}`,
    reply: "Your savings balance is ₹40,500.",
  },
];

const FLOW = [
  { title: "Browser", sub: "AudioWorklet · PCM 16 kHz in, 24 kHz out", tag: "audio stream" },
  { title: "Google ADK + Gemini Live", sub: "agent · turn handling · tool calls", tag: "websocket" },
  { title: "Azure MCP Server", sub: "11 tools · Azure Container Apps", tag: "≈ 0.3 s per call" },
  { title: "Neon PostgreSQL", sub: "accounts · transactions · tool_execution_logs", tag: "NUMERIC(14,2)" },
];

const GUARDS = [
  ["Identity", "JWT user_id is injected by a callback, so a tool call cannot name another customer."],
  ["Precision", "Amounts are stored as NUMERIC(14,2), never as floating point."],
  ["Audit", "Every tool call writes a tool_execution_logs row: tool name, status, latency."],
];

export default function Landing({ onLaunch, loading }: Props) {
  const root = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const tiltRef = useRef<HTMLDivElement>(null);
  const phaseRef = useRef<Phase>("idle");
  const mouseRef = useRef({ x: 0.5, y: 0.5, inside: false });
  const visibleRef = useRef(true);
  const reduceRef = useRef(false);
  const [idx, setIdx] = useState(0);
  const [phase, setPhase] = useState<Phase>("idle");
  const [tab, setTab] = useState(0);
  const [health, setHealth] = useState<Health>({ state: "warming" });

  // Real agent status. Also warms the container if it was scaled to zero.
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

  // Cycle bilingual exchanges
  useEffect(() => {
    let cancelled = false;
    const timers: ReturnType<typeof setTimeout>[] = [];
    const go = (i: number) => {
      if (cancelled) return;
      setIdx(i);
      setPhase("user");
      phaseRef.current = "user";
      timers.push(setTimeout(() => { setPhase("tool"); phaseRef.current = "tool"; }, 2300));
      timers.push(setTimeout(() => { setPhase("ai"); phaseRef.current = "ai"; }, 3400));
      timers.push(setTimeout(() => { setPhase("idle"); phaseRef.current = "idle"; }, 6200));
      timers.push(setTimeout(() => go((i + 1) % EXCHANGES.length), 7000));
    };
    timers.push(setTimeout(() => go(0), 1200));
    return () => { cancelled = true; timers.forEach(clearTimeout); };
  }, []);

  // Canvas sine-wave visualizer (pauses when off-screen or tab hidden)
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    let raf = 0;
    let level = 0.2;
    let w = 0, h = 0;

    const resize = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const r = canvas.getBoundingClientRect();
      w = r.width; h = r.height;
      canvas.width = w * dpr; canvas.height = h * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    resize();
    window.addEventListener("resize", resize);

    const io = new IntersectionObserver(([e]) => { visibleRef.current = e.isIntersecting; }, { threshold: 0 });
    io.observe(canvas);

    const draw = (ms: number) => {
      raf = requestAnimationFrame(draw);
      if (!visibleRef.current || document.hidden) return;
      const t = ms / 1000;
      const p = phaseRef.current;
      const target = p === "user" ? 0.95 : p === "ai" ? 0.75 : p === "tool" ? 0.12 : 0.22;
      level += (target - level) * 0.06;
      const m = mouseRef.current;
      const boost = m.inside ? 1 + (1 - Math.abs(m.y - 0.5) * 2) * 0.7 : 1;
      const color = p === "ai" ? "5,150,105" : p === "idle" ? "71,85,105" : "37,99,235";
      ctx.clearRect(0, 0, w, h);
      const layers = [
        { f: 2.2, s: 1.6, a: 1, alpha: 1, lw: 2 },
        { f: 3.4, s: -1.1, a: 0.6, alpha: 0.45, lw: 1.5 },
        { f: 5.1, s: 2.2, a: 0.35, alpha: 0.22, lw: 1 },
      ];
      layers.forEach((L, i) => {
        ctx.beginPath();
        for (let x = 0; x <= w; x += 2) {
          const nx = x / w;
          const env = Math.pow(Math.sin(Math.PI * nx), 2);
          const phaseShift = t * L.s + (m.inside ? (m.x - 0.5) * 3 : 0) + i;
          const y = h / 2 + Math.sin(nx * Math.PI * 2 * L.f + phaseShift) * (h * 0.36) * L.a * level * boost * env;
          if (x === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        }
        ctx.strokeStyle = `rgba(${color},${L.alpha})`;
        ctx.lineWidth = L.lw;
        ctx.stroke();
      });
    };
    raf = requestAnimationFrame(draw);
    return () => {
      cancelAnimationFrame(raf);
      io.disconnect();
      window.removeEventListener("resize", resize);
    };
  }, []);

  // GSAP: hero timeline + scroll triggers
  useEffect(() => {
    gsap.registerPlugin(ScrollTrigger);
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    reduceRef.current = reduce;
    if (reduce) return;
    const ctx = gsap.context(() => {
      const tl = gsap.timeline({ defaults: { ease: "power4.out" } });
      tl.from(".mask-inner", { yPercent: 110, duration: 1.0, stagger: 0.1 })
        .from(".hero-sub", { y: 14, opacity: 0, duration: 0.7 }, "-=0.55")
        .from(".hero-cta", { y: 14, opacity: 0, duration: 0.6 }, "-=0.5")
        .from(".hero-widget", { y: 20, opacity: 0, duration: 0.8 }, "-=0.8");

      gsap.utils.toArray<HTMLElement>(".bento-card").forEach((el, i) => {
        gsap.from(el, {
          y: 32, opacity: 0, duration: 0.8, ease: "power3.out", delay: i * 0.04,
          scrollTrigger: { trigger: el, start: "top 88%" },
        });
      });
      gsap.from(".cta-banner", {
        y: 24, opacity: 0, duration: 0.8, ease: "power3.out",
        scrollTrigger: { trigger: ".cta-banner", start: "top 92%" },
      });
    }, root);
    return () => ctx.revert();
  }, []);

  const ex = EXCHANGES[idx];
  const cur = TABS[tab];

  const onMove = (e: React.MouseEvent<HTMLDivElement>) => {
    const s = e.currentTarget.getBoundingClientRect();
    const px = (e.clientX - s.left) / s.width;
    const py = (e.clientY - s.top) / s.height;
    if (tiltRef.current && !reduceRef.current) {
      gsap.to(tiltRef.current, { rotateX: (0.5 - py) * 8, rotateY: (px - 0.5) * 8, duration: 0.6, ease: "power3.out", overwrite: "auto" });
    }
    const c = canvasRef.current;
    if (!c) return;
    const r = c.getBoundingClientRect();
    mouseRef.current = {
      x: Math.min(Math.max((e.clientX - r.left) / r.width, 0), 1),
      y: Math.min(Math.max((e.clientY - r.top) / r.height, 0), 1),
      inside: true,
    };
  };

  const onLeave = () => {
    mouseRef.current.inside = false;
    if (tiltRef.current) {
      gsap.to(tiltRef.current, { rotateX: 0, rotateY: 0, duration: 0.9, ease: "power3.out", overwrite: "auto" });
    }
  };

  const dotColor = health.state === "ready" ? "#059669" : health.state === "offline" ? "#E11D48" : "#94A3B8";
  const healthText =
    health.state === "ready"
      ? `Agent ready · ${health.ms}ms · centralindia`
      : health.state === "offline"
      ? "Agent offline"
      : "Waking agent… first request can take ~30s";

  return (
    <div ref={root} className="vb">
      <style>{`
        @import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&family=JetBrains+Mono:wght@400;500&family=Dancing+Script:wght@600;700&family=Noto+Sans+Devanagari:wght@500;700&display=swap');
        .vb{--ease:cubic-bezier(.2,0,0,1);background:#FFFFFF;color:#475569;font-family:'Plus Jakarta Sans','Noto Sans Devanagari',system-ui,sans-serif;min-height:100vh}
        .vb *{box-sizing:border-box}
        .vb h1,.vb h2,.vb h3{color:#0F172A;font-family:'Plus Jakarta Sans','Noto Sans Devanagari',sans-serif;letter-spacing:-0.02em;margin:0}
        .vb .mono{font-family:'JetBrains Mono','Noto Sans Devanagari',ui-monospace,monospace;font-variant-numeric:tabular-nums}
        .vb .wrap{max-width:1180px;margin:0 auto;padding:0 28px}
        .vb nav{border-bottom:1px solid #E2E8F0}
        .vb .nav-in{height:64px;display:flex;align-items:center;justify-content:space-between;gap:16px}
        .vb .brand{color:#0F172A;font-family:'Dancing Script',cursive;font-weight:700;font-size:28px;line-height:1;display:inline-flex;align-items:baseline;gap:8px}
        .vb .brand .hi{font-family:'Noto Sans Devanagari',sans-serif;font-weight:700;font-size:20px;letter-spacing:0}
        .vb .live{display:inline-flex;align-items:center;gap:8px;font-size:12px;color:#475569}
        .vb .dot{width:7px;height:7px;border-radius:50%;background:#059669;box-shadow:0 0 0 0 rgba(5,150,105,.5);animation:vbpulse 2s infinite;flex:none}
        @keyframes vbpulse{0%{box-shadow:0 0 0 0 rgba(5,150,105,.45)}70%{box-shadow:0 0 0 8px rgba(5,150,105,0)}100%{box-shadow:0 0 0 0 rgba(5,150,105,0)}}
        .vb .hero{display:grid;grid-template-columns:1.05fr .95fr;gap:56px;align-items:center;padding:56px 0 80px}
        @media(max-width:900px){.vb .hero{grid-template-columns:1fr;padding:40px 0 56px;gap:32px}}
        .vb .eyebrow{font-size:12px;color:#2563EB;letter-spacing:.08em;text-transform:uppercase;font-weight:600;margin-bottom:20px}
        .vb h1{font-size:clamp(38px,5.2vw,62px);line-height:1.06;font-weight:800}
        .vb .mask{overflow:hidden;display:block;padding-bottom:.08em}
        .vb .mask-inner{display:block}
        .vb .hero-sub{margin-top:24px;font-size:17px;line-height:1.65;max-width:520px}
        .vb .btn{display:inline-flex;align-items:center;gap:8px;background:#2563EB;color:#fff;border:0;border-radius:10px;padding:14px 22px;font:600 15px 'Plus Jakarta Sans',sans-serif;cursor:pointer;transition:background .15s var(--ease),transform .15s var(--ease)}
        .vb .btn:hover{background:#1D4ED8;transform:translateY(-1px)}
        .vb .btn:focus-visible,.vb .tab:focus-visible{outline:2px solid #2563EB;outline-offset:3px}
        .vb .btn:disabled{opacity:.6;cursor:wait;transform:none}
        .vb .hero-cta{margin-top:32px;display:flex;align-items:center;gap:20px;flex-wrap:wrap}
        .vb .note{font-size:12.5px;color:#64748B}
        .vb .card{background:#fff;border:1px solid #E2E8F0;border-radius:16px}
        .vb .widget{overflow:hidden}
        .vb .w-head{display:flex;justify-content:space-between;align-items:center;padding:14px 18px;border-bottom:1px solid #E2E8F0;background:#F8FAFC}
        .vb .badge{font-size:11.5px;border:1px solid #E2E8F0;background:#fff;border-radius:6px;padding:3px 8px;color:#0F172A}
        .vb canvas{display:block;width:100%;height:150px}
        .vb .w-body{padding:18px;display:grid;gap:12px;min-height:210px;border-top:1px solid #E2E8F0}
        .vb .line{transition:opacity .3s var(--ease),transform .3s var(--ease);opacity:.18;transform:translateY(4px)}
        .vb .line.on{opacity:1;transform:none}
        .vb .who{font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:#64748B;margin-bottom:4px;font-weight:600}
        .vb .say{font-size:16px;color:#0F172A;line-height:1.5}
        .vb .toolrow{display:inline-flex;gap:10px;align-items:center;font-size:12.5px;background:#F8FAFC;border:1px solid #E2E8F0;border-radius:8px;padding:6px 10px;color:#0F172A}
        .vb .ms{color:#059669}
        .vb section.band{border-top:1px solid #E2E8F0;padding:72px 0}
        .vb .sec-title{font-size:clamp(28px,3.6vw,40px);font-weight:700;max-width:640px}
        .vb .sec-sub{margin-top:14px;max-width:560px;line-height:1.65}
        .vb .bento{display:grid;grid-template-columns:repeat(6,1fr);gap:20px;margin-top:40px}
        .vb .c1{grid-column:span 3}.vb .c2{grid-column:span 3}.vb .c3{grid-column:span 6}
        @media(max-width:900px){.vb .c1,.vb .c2,.vb .c3{grid-column:span 6}}
        .vb .bento-card{padding:26px}
        .vb .bento-card h3{font-size:19px;font-weight:700;margin-bottom:6px}
        .vb .tabs{display:flex;gap:6px;margin:18px 0 14px}
        .vb .tab{border:1px solid #E2E8F0;background:#fff;color:#475569;border-radius:8px;padding:7px 14px;font:500 13.5px 'Plus Jakarta Sans','Noto Sans Devanagari',sans-serif;cursor:pointer;transition:all .15s var(--ease)}
        .vb .tab.on{border-color:#2563EB;color:#2563EB;background:#F8FAFC}
        .vb .fade{animation:vbfade .25s var(--ease)}
        @keyframes vbfade{from{opacity:0;transform:translateY(4px)}to{opacity:1;transform:none}}
        .vb pre{margin:0;background:#F8FAFC;border:1px solid #E2E8F0;border-radius:10px;padding:14px;font-size:12.5px;line-height:1.6;color:#0F172A;overflow:auto}
        .vb .node{fill:#fff;stroke:#0F172A;stroke-width:1.5;animation:vbnode 4s infinite}
        @keyframes vbnode{0%,8%{fill:#059669;stroke:#059669}30%,100%{fill:#fff;stroke:#0F172A}}
        .vb .g2{display:grid;grid-template-columns:1.25fr 1fr;gap:24px;margin-top:18px}
        @media(max-width:900px){.vb .g2{grid-template-columns:1fr}}
        .vb .spec{border:1px solid #E2E8F0;border-radius:12px;overflow:hidden}
        .vb .spec .row{display:grid;grid-template-columns:110px 1fr;gap:16px;padding:14px 18px;border-bottom:1px solid #E2E8F0}
        .vb .spec .row:last-child{border-bottom:0}
        .vb .k{font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:#64748B;font-weight:600;padding-top:2px}
        .vb .v{font-size:13px;color:#0F172A;line-height:1.6}
        .vb .cta-banner{display:flex;justify-content:space-between;align-items:center;gap:24px;padding:36px;flex-wrap:wrap}
        .vb .cta-banner h2{font-size:26px;font-weight:700}
        .vb footer{padding:32px 0;border-top:1px solid #E2E8F0;font-size:12.5px;color:#64748B}
        .vb .stage{perspective:1200px;position:relative;padding:40px 28px 44px 0}
        .vb .tilt{position:relative;transform-style:preserve-3d;will-change:transform}
        .vb .back{position:absolute;inset:0;border:1px solid #E2E8F0;border-radius:16px;background:#F8FAFC}
        .vb .back1{transform:translateZ(-30px) translate(14px,14px)}
        .vb .back2{transform:translateZ(-60px) translate(28px,28px);background:#fff}
        .vb .hero-widget{position:relative;box-shadow:0 30px 60px -30px rgba(15,23,42,.22)}
        .vb .chip{position:absolute;background:#fff;border:1px solid #E2E8F0;border-radius:10px;padding:8px 12px;font-size:12px;color:#0F172A;box-shadow:0 10px 24px -12px rgba(15,23,42,.28);white-space:nowrap;opacity:0;transition:opacity .3s var(--ease)}
        .vb .chip.on{opacity:1}
        .vb .chip-a{top:-36px;right:20px;transform:translateZ(40px)}
        .vb .chip-b{bottom:-36px;left:20px;transform:translateZ(40px)}
        .vb .chip .lbl{color:#64748B;margin-right:8px}
        @media(max-width:900px){.vb .stage{padding:36px 0 40px}.vb .chip-a{right:8px}.vb .chip-b{left:8px}.vb .back{display:none}}
        @media (prefers-reduced-motion: reduce){.vb *{animation:none!important;transition:none!important}.vb .tilt{transform:none!important}}
      `}</style>

      <nav>
        <div className="wrap nav-in">
          <span className="brand">VoiceBank <b className="hi">सहायक</b></span>
          <span className="live mono" aria-live="polite">
            <i className="dot" style={{ background: dotColor, animation: health.state === "ready" ? undefined : "none" }} />
            {healthText}
          </span>
        </div>
      </nav>

      <main className="wrap">
        <div className="hero">
          <div>
            <div className="eyebrow mono">English · हिन्दी · मराठी</div>
            <h1>
              <span className="mask"><span className="mask-inner">Banking in your</span></span>
              <span className="mask"><span className="mask-inner">mother tongue.</span></span>
              <span className="mask"><span className="mask-inner" style={{ color: "#475569", fontWeight: 600 }}>Grounded in real{"\u2011"}time data.</span></span>
            </h1>
            <p className="hero-sub">
              Speak a question in English, Hindi or Marathi. Google ADK and the Gemini Live API
              handle the conversation, and every figure comes from Azure-hosted MCP tools
              reading a real database, not from the model&apos;s memory.
            </p>
            <div className="hero-cta">
              <button className="btn" onClick={onLaunch} disabled={loading}>
                {loading ? "Launching…" : "Launch Live Demo Dashboard →"}
              </button>
              <span className="note">No login · demo data only</span>
            </div>
          </div>

          <div className="stage" onMouseMove={onMove} onMouseLeave={onLeave}>
            <div className="tilt" ref={tiltRef}>
              <div className="back back1" />
              <div className="back back2" />
              <div className="hero-widget card widget">
                <div className="w-head">
                  <span className="live mono"><i className="dot" />Gemini Live</span>
                  <span className="badge mono">{ex.lang} · sample</span>
                </div>
                <canvas ref={canvasRef} aria-hidden="true" />
                <div className="w-body">
                  <div className={`line ${phase !== "idle" ? "on" : ""}`}>
                    <div className="who">Customer</div>
                    <div className="say">{ex.user}</div>
                  </div>
                  <div className={`line ${phase === "tool" || phase === "ai" ? "on" : ""}`}>
                    <span className="toolrow mono">
                      MCP: {ex.tool} <span className="ms">{ex.ms}ms</span>
                    </span>
                  </div>
                  <div className={`line ${phase === "ai" ? "on" : ""}`}>
                    <div className="who">Assistant</div>
                    <div className="say mono" style={{ fontSize: 14.5 }}>{ex.ai}</div>
                  </div>
                </div>
              </div>
              <div className={`chip chip-a mono ${phase === "tool" || phase === "ai" ? "on" : ""}`}>
                <span className="lbl">tool</span>{ex.tool} <span className="ms">{ex.ms}ms</span>
              </div>
              <div className={`chip chip-b mono ${phase === "ai" ? "on" : ""}`}>
                <span className="lbl">NUMERIC(14,2)</span>{ex.val}
              </div>
            </div>
          </div>
        </div>

        <section className="band">
          <h2 className="sec-title">One question, three languages, the same numbers.</h2>
          <p className="sec-sub">
            The model never invents a balance. It calls a tool, the tool queries the database,
            and the answer is spoken back in the language you used.
          </p>

          <div className="bento">
            <div className="bento-card card c1">
              <h3>Language switcher</h3>
              <div style={{ fontSize: 14 }}>Pick a language to see the query and the tool call behind it.</div>
              <div className="tabs" role="tablist" aria-label="Language">
                {TABS.map((t, i) => (
                  <button
                    key={t.key}
                    role="tab"
                    aria-selected={i === tab}
                    className={`tab ${i === tab ? "on" : ""}`}
                    onClick={() => setTab(i)}
                  >
                    {t.label}
                  </button>
                ))}
              </div>
              <div key={tab} className="fade">
                <div className="who" style={{ marginBottom: 6 }}>Query</div>
                <div style={{ color: "#0F172A", fontSize: 15, marginBottom: 14 }}>{cur.query}</div>
                <pre className="mono">{cur.payload}</pre>
                <div className="who" style={{ margin: "14px 0 6px" }}>Spoken reply</div>
                <div style={{ color: "#0F172A", fontSize: 15 }}>{cur.reply}</div>
              </div>
            </div>

            <div className="bento-card card c2">
              <h3>End-to-end flow</h3>
              <div style={{ fontSize: 14 }}>Audio in, tool call, database read, audio out.</div>
              <svg viewBox="0 0 600 400" width="100%" style={{ marginTop: 12 }} role="img" aria-label="Browser to Gemini Live to MCP server to Neon PostgreSQL">
                <path d="M40 50 L40 350" stroke="#E2E8F0" strokeWidth="2" fill="none" />
                <circle r="5" fill="#2563EB">
                  <animateMotion dur="4s" repeatCount="indefinite" path="M40 50 L40 350" keyPoints="0;1;1" keyTimes="0;0.75;1" calcMode="linear" />
                </circle>
                {FLOW.map((n, i) => {
                  const y = 50 + i * 100;
                  return (
                    <g key={n.title}>
                      <circle className="node" cx={40} cy={y} r="9" style={{ animationDelay: `${i}s` }} />
                      <text x={72} y={y - 3} fontSize="16" fontWeight="700" fill="#0F172A" fontFamily="Plus Jakarta Sans, sans-serif">{n.title}</text>
                      <text x={72} y={y + 18} fontSize="12.5" fill="#64748B" fontFamily="JetBrains Mono, monospace">{n.sub}</text>
                      <text x={580} y={y + 5} fontSize="12" textAnchor="end" fill="#2563EB" fontFamily="JetBrains Mono, monospace">{n.tag}</text>
                    </g>
                  );
                })}
              </svg>
            </div>

            <div className="bento-card card c3">
              <h3>Guardrails and determinism</h3>
              <div style={{ fontSize: 14 }}>The parts that keep a voice interface honest about money.</div>
              <div className="g2">
                <div className="spec">
                  {GUARDS.map(([k, v]) => (
                    <div className="row" key={k}>
                      <div className="k">{k}</div>
                      <div className="v mono">{v}</div>
                    </div>
                  ))}
                </div>
                <div>
                  <div className="who" style={{ marginBottom: 8 }}>Sample audit rows</div>
                  <pre className="mono">{`tool_name                 status  latency_ms
get_account_balance       ok      370
get_loan_details          ok      325
get_recent_transactions   ok      319`}</pre>
                </div>
              </div>
            </div>
          </div>
        </section>

        <section className="band" style={{ paddingTop: 0, borderTop: 0 }}>
          <div className="card cta-banner">
            <div>
              <h2>See it answer in your language.</h2>
              <div style={{ marginTop: 8, fontSize: 14.5 }}>Opens the live dashboard with demo data. No sign-up.</div>
            </div>
            <button className="btn" onClick={onLaunch} disabled={loading}>
              {loading ? "Launching…" : "Open Interactive Demo →"}
            </button>
          </div>
        </section>
      </main>

      <footer>
        <div className="wrap mono">Google ADK · Gemini Live API · Azure Container Apps · MCP · Neon PostgreSQL</div>
      </footer>
    </div>
  );
}