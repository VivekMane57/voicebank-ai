"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { Mic, Square, Send, RefreshCw, ShieldCheck, Landmark, Eye, EyeOff, CheckCircle2 } from "lucide-react";
import { PcmAudioPlayer } from "@/lib/audioPlayer";

const HTTP_URL =
  process.env.NEXT_PUBLIC_AGENT_HTTP_URL ||
  "https://voicebank-agent.livelyhill-10964d4e.centralindia.azurecontainerapps.io";
const WS_URL =
  process.env.NEXT_PUBLIC_AGENT_WS_URL ||
  "wss://voicebank-agent.livelyhill-10964d4e.centralindia.azurecontainerapps.io";

type LangCode = "auto" | "en" | "hi" | "mr";
type Orb = "idle" | "connecting" | "listening" | "thinking" | "speaking";
type AccountKind = "savings" | "current";

const ACCOUNTS: { kind: AccountKind; label: string }[] = [
  { kind: "savings", label: "Savings Account" },
  { kind: "current", label: "Current Account" },
];

const LANGS: { code: LangCode; label: string }[] = [
  { code: "auto", label: "Any language" },
  { code: "en", label: "English" },
  { code: "hi", label: "हिन्दी" },
  { code: "mr", label: "मराठी" },
];

const TOOL_LABELS: Record<string, string> = {
  get_account_balance: "Checked account balance",
  get_recent_transactions: "Fetched recent transactions",
  search_transactions: "Searched transactions",
  calculate_emi: "Calculated EMI",
  get_loan_details: "Fetched loan details",
  get_fd_details: "Fetched fixed deposits",
  get_rd_details: "Fetched recurring deposits",
  register_complaint: "Registered a complaint",
  check_complaint_status: "Checked complaint status",
  create_support_escalation: "Escalated to a bank officer",
  simulate_demo_transaction: "Posted a demo transaction",
  verify_account: "Verified account digits",
};

interface TranscriptItem {
  id: string;
  role: "user" | "assistant" | "tool";
  text: string;
  final?: boolean;
  tool?: string;
}

interface SnapshotData {
  user_id?: string;
  [key: string]: any;
}

const PANEL = "border-2 border-[#0B2A5B] bg-white";
const PANEL_HEAD = "bg-[#0B2A5B] px-4 py-2 text-[15px] font-bold text-white";
const TH = "border border-[#0B2A5B] bg-[#DCE7F7] px-3 py-2 text-left text-[14px] font-bold text-[#0B2A5B]";
const TD = "border border-[#8FA5C6] px-3 py-2 text-[14px] text-[#111827]";
const INPUT =
  "h-10 border-2 border-[#0B2A5B] bg-white px-3 text-[14px] text-[#111827] placeholder-[#6B7280] focus:outline-none focus:ring-2 focus:ring-[#0B4FB3]/40";
const BTN =
  "h-10 border-2 border-[#0B2A5B] bg-[#0B4FB3] px-5 text-[14px] font-bold text-white hover:bg-[#0B2A5B] disabled:opacity-50";
const HEADER_SELECT =
  "h-9 border border-white/60 bg-[#0B2A5B] px-2 text-[13px] font-semibold text-white focus:outline-none focus:ring-2 focus:ring-white/60";

const SAMPLE_CHIPS = [
  { label: "Savings balance", q: "What is my savings account balance?" },
  { label: "मेरा home loan EMI", q: "मेरा home loan EMI कितना है?" },
  { label: "माझे शेवटचे व्यवहार", q: "माझे शेवटचे ३ व्यवहार सांग" },
];

const PRESETS = [
  { label: "Zomato ₹1,500", t: "debit" as const, a: "1500", d: "UPI - Zomato Order" },
  { label: "Salary ₹50,000", t: "credit" as const, a: "50000", d: "Salary Credit" },
  { label: "Netflix ₹649", t: "debit" as const, a: "649", d: "Netflix Subscription" },
];

const BALANCE_KEYS = ["balance_inr", "balance", "current_balance", "available_balance", "savings_balance"];

function formatINR(val: unknown): string {
  const num = Number(val);
  if (val === undefined || val === null || val === "" || Number.isNaN(num)) return "—";
  return new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 }).format(num);
}

function unwrap(node: any, depth = 0): any {
  if (depth > 6) return node;
  if (typeof node === "string") {
    try {
      return unwrap(JSON.parse(node), depth + 1);
    } catch {
      return node;
    }
  }
  if (node && typeof node === "object" && !Array.isArray(node)) {
    if (Array.isArray(node.content) && node.content[0] && node.content[0].text !== undefined) {
      return unwrap(node.content[0].text, depth + 1);
    }
    if (node.structuredContent) return unwrap(node.structuredContent, depth + 1);
    const keys = Object.keys(node);
    const isEnvelope = "tool" in node || "status" in node || "latency_ms" in node;
    if (node.data !== undefined && (isEnvelope || keys.length <= 3)) return unwrap(node.data, depth + 1);
    if (node.result !== undefined && (isEnvelope || keys.length <= 3)) return unwrap(node.result, depth + 1);
  }
  return node;
}

function pick(obj: any, keys: string[]): any {
  if (!obj || typeof obj !== "object") return undefined;
  for (const k of keys) {
    if (obj[k] !== undefined && obj[k] !== null && obj[k] !== "") return obj[k];
  }
  return undefined;
}

function pickNumLike(obj: any, patterns: RegExp[], exclude = /date|day|count|tenure|paid|status|rate/i): any {
  if (!obj || typeof obj !== "object") return undefined;
  for (const re of patterns) {
    for (const [k, v] of Object.entries(obj)) {
      if (re.test(k) && !exclude.test(k) && v !== null && v !== "" && typeof v !== "object" && !Number.isNaN(Number(v))) {
        return v;
      }
    }
  }
  return undefined;
}

function findList(node: any, keys: string[]): any[] {
  const u = unwrap(node);
  if (Array.isArray(u)) return u;
  if (u && typeof u === "object") {
    for (const k of keys) {
      const v = unwrap(u[k]);
      if (Array.isArray(v)) return v;
    }
    for (const v of Object.values(u)) {
      const w = unwrap(v);
      if (Array.isArray(w)) return w;
    }
  }
  return [];
}

function accType(a: any): string {
  return String(a?.account_type ?? a?.type ?? a?.account ?? a?.product ?? "").toLowerCase();
}

function accLast4(a: any): string | undefined {
  const direct = pick(a, ["last4", "last_4", "account_last4", "last_four", "last4_digits"]);
  if (direct !== undefined) return String(direct).slice(-4);
  const num = pick(a, ["account_number_masked", "account_number", "account_no", "masked_account_number", "masked_account"]);
  const m = num !== undefined ? String(num).match(/(\d{4})\D*$/) : null;
  return m ? m[1] : undefined;
}

function extractAccounts(...nodes: any[]): any[] {
  const all: any[] = [];
  for (const n of nodes) {
    const u = unwrap(n);
    if (!u || typeof u !== "object" || (!Array.isArray(u) && u.error)) continue;
    const list = Array.isArray(u) ? u : Array.isArray(u.accounts) ? u.accounts : [u];
    for (const item of list) {
      const a = unwrap(item);
      if (a && typeof a === "object" && pick(a, BALANCE_KEYS) !== undefined) all.push(a);
    }
  }
  const seen = new Set<string>();
  return all.filter((a) => {
    const key = accType(a) || accLast4(a) || JSON.stringify(a);
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

function appendOrReplace(prevText: string, incoming: string): string {
  const a = prevText.replace(/\s+/g, " ").trim();
  const b = incoming.replace(/\s+/g, " ").trim();
  if (!b) return prevText;
  if (b.includes(a)) return incoming;
  if (a.includes(b)) return prevText;
  return prevText + incoming;
}

function describeTool(name: unknown, args: unknown): string {
  const label = TOOL_LABELS[String(name)] ?? String(name).replace(/_/g, " ");
  const acc = (args as Record<string, unknown> | null)?.account_type;
  return acc ? `${label} (${String(acc)})` : label;
}

function pcmLevel(buffer: ArrayBuffer): number {
  const samples = new Int16Array(buffer, 0, Math.floor(buffer.byteLength / 2));
  if (samples.length === 0) return 0;
  let sum = 0;
  for (let i = 0; i < samples.length; i++) sum += samples[i] * samples[i];
  return Math.sqrt(sum / samples.length);
}

const txKey = (t: any) =>
  String(
    t?.id ?? t?.txn_ref ?? t?.transaction_id ?? `${t?.description}|${t?.txn_date ?? t?.date}|${t?.amount_inr ?? t?.amount}`
  );

const rawDate = (t: any) => t?.txn_date ?? t?.transaction_date ?? t?.date ?? t?.created_at ?? "";

function parseDate(raw: unknown): Date | null {
  if (!raw) return null;
  const d = new Date(String(raw).replace(" ", "T"));
  return Number.isNaN(d.getTime()) ? null : d;
}

function dateLabel(d: Date | null, raw: unknown): string {
  if (!d) return String(raw || "");
  return d.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });
}

function timeLabel(d: Date | null): string {
  if (!d) return "";
  return d.toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit", hour12: true }).toUpperCase();
}

const cleanMerchant = (s: string) => s.replace(/^UPI\s*[-/]\s*/i, "").trim() || s;

function useAnimatedNumber(target: number | undefined, ms = 700): number | undefined {
  const [val, setVal] = useState<number | undefined>(target);
  const prev = useRef<number | undefined>(target);
  useEffect(() => {
    if (target === undefined || Number.isNaN(target)) {
      setVal(undefined);
      prev.current = undefined;
      return undefined;
    }
    const from = prev.current === undefined ? target : prev.current;
    prev.current = target;
    if (from === target || window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      setVal(target);
      return undefined;
    }
    let raf = 0;
    const t0 = performance.now();
    const step = (now: number) => {
      const p = Math.min((now - t0) / ms, 1);
      setVal(from + (target - from) * (1 - Math.pow(1 - p, 3)));
      if (p < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [target, ms]);
  return val;
}

function BalanceFigure({ value }: { value: number | undefined }) {
  const anim = useAnimatedNumber(value);
  const [flash, setFlash] = useState<"" | "up" | "down">("");
  const last = useRef<number | undefined>(undefined);
  useEffect(() => {
    if (value === undefined || Number.isNaN(value)) return undefined;
    const p = last.current;
    last.current = value;
    if (p === undefined || p === value) return undefined;
    setFlash(value > p ? "up" : "down");
    const id = window.setTimeout(() => setFlash(""), 1200);
    return () => window.clearTimeout(id);
  }, [value]);
  return (
    <span
      className={`tn text-[30px] font-bold leading-none transition-colors duration-700 ${
        flash === "up" ? "text-[#0B7A45]" : flash === "down" ? "text-[#B42318]" : "text-[#0B2A5B]"
      }`}
    >
      {anim === undefined ? "—" : formatINR(anim)}
    </span>
  );
}

export default function VoiceBankPage() {
  const [token, setToken] = useState<string>("");
  const [role, setRole] = useState<"customer" | "admin">("customer");
  const [displayName, setDisplayName] = useState<string>("Vivek Mane");
  const [userId, setUserId] = useState<string>("demo_user_01");
  const [lang, setLang] = useState<LangCode>("auto");

  const [snapshot, setSnapshot] = useState<SnapshotData | null>(null);
  const [loadingSnap, setLoadingSnap] = useState<boolean>(false);
  const [snapError, setSnapError] = useState<string>("");

  const [voiceActive, setVoiceActive] = useState<boolean>(false);
  const [voiceStatus, setVoiceStatus] = useState<string>("Tap the mic to talk to Sahayak");
  const [orb, setOrb] = useState<Orb>("idle");
  const [activeTool, setActiveTool] = useState<string>("");
  const [thinkSecs, setThinkSecs] = useState<number>(0);
  const [transcripts, setTranscripts] = useState<TranscriptItem[]>([]);
  const [lastLatency, setLastLatency] = useState<number | null>(null);
  const lastVoiceAtRef = useRef<number | null>(null);
  const noiseFloorRef = useRef<number>(100);
  const speakingRef = useRef<boolean>(false);
  const toolPendingRef = useRef<boolean>(false);
  const wsRef = useRef<WebSocket | null>(null);
  const micStreamRef = useRef<MediaStream | null>(null);
  const captureCtxRef = useRef<AudioContext | null>(null);
  const playerRef = useRef<PcmAudioPlayer | null>(null);
  const workletRef = useRef<AudioWorkletNode | null>(null);
  const pingRef = useRef<number | null>(null);
  const chatListRef = useRef<HTMLDivElement | null>(null);
  const [connecting, setConnecting] = useState<boolean>(false);

  const [chatInput, setChatInput] = useState<string>("");
  const [chatSessionId, setChatSessionId] = useState<string | null>(null);
  const [sendingChat, setSendingChat] = useState<boolean>(false);

  const [simAmount, setSimAmount] = useState<string>("1500");
  const [simType, setSimType] = useState<"debit" | "credit">("debit");
  const [simDesc, setSimDesc] = useState<string>("UPI - Zomato Order");
  const [simLoading, setSimLoading] = useState<boolean>(false);
  const [simNote, setSimNote] = useState<string>("");

  const [revealDigits, setRevealDigits] = useState<boolean>(false);
  const [account, setAccount] = useState<AccountKind>("savings");
  const accountRef = useRef<AccountKind>("savings");
  const [customers, setCustomers] = useState<{ user_id: string; name: string }[]>([]);
  const [viewUser, setViewUser] = useState<string>("");
  const viewUserRef = useRef<string>("");
  const [newKeys, setNewKeys] = useState<Set<string>>(new Set());
  const seenTxRef = useRef<Set<string> | null>(null);

  const fetchSnapshot = useCallback(async (jwt: string, acc: AccountKind = accountRef.current) => {
    setLoadingSnap(true);
    try {
      const who = viewUserRef.current ? `&user_id=${encodeURIComponent(viewUserRef.current)}` : "";
      const res = await fetch(`${HTTP_URL}/api/dashboard/snapshot?account=${acc}${who}`, {
        headers: { Authorization: `Bearer ${jwt}` },
      });
      if (res.ok) {
        const data = await res.json();
        console.info("[snapshot]", data);
        if (acc !== accountRef.current) return;
        setSnapshot(data);
        setSnapError("");
      } else {
        console.error("[snapshot] HTTP", res.status);
        setSnapError(`Couldn't load your accounts (error ${res.status}). Press Refresh to try again.`);
      }
    } catch (err) {
      console.error("[snapshot] network error", err);
      setSnapError("Couldn't reach the bank server. Check that the agent is running, then press Refresh.");
    } finally {
      setLoadingSnap(false);
    }
  }, []);

  const login = useCallback(
    async (selectedRole: "customer" | "admin") => {
      try {
        const res = await fetch(`${HTTP_URL}/api/auth/demo-login`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ role: selectedRole }),
        });
        if (!res.ok) {
          setSnapError(`Sign-in failed (error ${res.status}).`);
          return;
        }
        const data = await res.json();
        setToken(data.access_token);
        setRole(selectedRole);
        setDisplayName(data.display_name);
        setUserId(data.user_id);
        let target = "";
        let list: { user_id: string; name: string }[] = [];
        if (selectedRole === "admin") {
          const cr = await fetch(`${HTTP_URL}/api/admin/customers`, {
            headers: { Authorization: `Bearer ${data.access_token}` },
          });
          if (cr.ok) list = (await cr.json()).customers ?? [];
          target = list[0]?.user_id ?? "";
        }
        setCustomers(list);
        viewUserRef.current = target;
        setViewUser(target);
        seenTxRef.current = null;
        await fetchSnapshot(data.access_token);
      } catch (err) {
        console.error("[login] network error", err);
        setSnapError("Couldn't reach the bank server. Check that the agent is running, then press Refresh.");
      }
    },
    [fetchSnapshot]
  );

  const switchCustomer = (uid: string) => {
    viewUserRef.current = uid;
    setViewUser(uid);
    seenTxRef.current = null;
    if (token) void fetchSnapshot(token);
  };

  const switchAccount = (acc: AccountKind) => {
    if (acc === accountRef.current) return;
    accountRef.current = acc;
    setAccount(acc);
    seenTxRef.current = null;
    setSimNote("");
    if (token) void fetchSnapshot(token, acc);
  };

  useEffect(() => {
    document.title = "VoiceBank सहायक";
  }, []);

  useEffect(() => {
    void login("customer");
  }, [login]);

  useEffect(() => {
    if (orb !== "thinking") return undefined;
    const t0 = performance.now();
    setThinkSecs(0);
    const id = window.setInterval(() => setThinkSecs((performance.now() - t0) / 1000), 100);
    return () => window.clearInterval(id);
  }, [orb]);

  useEffect(() => {
    const list = chatListRef.current;
    list?.scrollTo({ top: list.scrollHeight, behavior: "smooth" });
  }, [transcripts]);

  const appendTranscript = (roleType: "user" | "assistant" | "tool", text: string, final = true, tool?: string) => {
    setTranscripts((prev) => {
      let open = -1;
      for (let i = prev.length - 1; i >= 0; i--) {
        if (prev[i].role === roleType && !prev[i].final) {
          open = i;
          break;
        }
      }
      if (open >= 0) {
        const updated = [...prev];
        const cur = updated[open];
        updated[open] = { ...cur, text: final ? appendOrReplace(cur.text, text) : cur.text + text, final };
        return updated;
      }
      return [...prev, { id: `${Date.now()}-${Math.random()}`, role: roleType, text, final, tool }];
    });
  };

  const stopVoiceSession = useCallback(async (finalStatus: string = "Tap the mic to talk to Sahayak") => {
    setVoiceActive(false);
    setConnecting(false);
    setVoiceStatus(finalStatus);
    setOrb("idle");
    setActiveTool("");
    if (pingRef.current !== null) {
      window.clearInterval(pingRef.current);
      pingRef.current = null;
    }
    const ws = wsRef.current;
    wsRef.current = null;
    if (ws) {
      ws.onopen = null;
      ws.onmessage = null;
      ws.onclose = null;
      try {
        if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: "end" }));
        ws.close(1000, "client stop");
      } catch {
        void 0;
      }
    }
    if (workletRef.current) {
      workletRef.current.port.onmessage = null;
      workletRef.current.disconnect();
      workletRef.current = null;
    }
    if (micStreamRef.current) {
      micStreamRef.current.getTracks().forEach((t) => t.stop());
      micStreamRef.current = null;
    }
    if (captureCtxRef.current) {
      const ctx = captureCtxRef.current;
      captureCtxRef.current = null;
      if (ctx.state !== "closed") await ctx.close().catch(() => undefined);
    }
    if (playerRef.current) {
      const player = playerRef.current;
      playerRef.current = null;
      await player.close().catch(() => undefined);
    }
  }, []);

  useEffect(() => {
    return () => {
      void stopVoiceSession();
    };
  }, [stopVoiceSession]);

  const startVoiceSession = async () => {
    if (!token || connecting) return;
    await stopVoiceSession();
    lastVoiceAtRef.current = null;
    noiseFloorRef.current = 100;
    speakingRef.current = false;
    toolPendingRef.current = false;
    setLastLatency(null);
    setConnecting(true);
    setOrb("connecting");
    setVoiceStatus("Allow microphone access…");

    let workletNode: AudioWorkletNode;
    try {
      if (!navigator.mediaDevices?.getUserMedia) {
        throw new Error("Microphone needs HTTPS or http://localhost");
      }
      const player = new PcmAudioPlayer(24000);
      playerRef.current = player;
      player.unlock();

      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      micStreamRef.current = stream;

      const audioCtx = new AudioContext();
      captureCtxRef.current = audioCtx;
      await audioCtx.resume();
      await audioCtx.audioWorklet.addModule("/pcm-processor.js");

      const source = audioCtx.createMediaStreamSource(stream);
      workletNode = new AudioWorkletNode(audioCtx, "pcm-capture-processor");
      workletRef.current = workletNode;
      const mute = audioCtx.createGain();
      mute.gain.value = 0;
      source.connect(workletNode);
      workletNode.connect(mute).connect(audioCtx.destination);
    } catch (err) {
      console.error("[voice] audio setup failed", err);
      const name = (err as DOMException)?.name;
      const msg =
        name === "NotAllowedError"
          ? "Microphone access was blocked. Allow it in the browser and try again."
          : name === "NotFoundError"
          ? "No microphone found. Connect one and try again."
          : `Couldn't start the microphone: ${(err as Error)?.message ?? String(err)}`;
      await stopVoiceSession(msg);
      return;
    }

    setVoiceStatus("Connecting…");
    const ws = new WebSocket(
      `${WS_URL}/ws/voice?token=${encodeURIComponent(token)}&lang=${lang}&account=${accountRef.current}`
    );
    ws.binaryType = "arraybuffer";
    wsRef.current = ws;

    let micFrames = 0;
    workletNode.port.onmessage = (event: MessageEvent<ArrayBuffer>) => {
      if (ws.readyState === WebSocket.OPEN) {
        const level = pcmLevel(event.data);
        const floor = noiseFloorRef.current;
        noiseFloorRef.current = level < floor ? level : Math.min(floor * 1.02 + 1, 1000);
        if (!speakingRef.current && level > Math.max(400, floor * 3)) {
          lastVoiceAtRef.current = performance.now();
        }
        ws.send(event.data);
        if (++micFrames === 1) console.info("[voice] first mic frame sent", event.data.byteLength, "bytes");
      }
    };

    ws.onopen = () => {
      setConnecting(false);
      setVoiceActive(true);
      setOrb("listening");
      setVoiceStatus("Sahayak is greeting you…");
      pingRef.current = window.setInterval(() => {
        if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: "ping" }));
      }, 20000);
    };

    ws.onmessage = (event) => {
      const player = playerRef.current;
      if (event.data instanceof ArrayBuffer) {
        if (lastVoiceAtRef.current !== null) {
          const secs = (performance.now() - lastVoiceAtRef.current) / 1000;
          lastVoiceAtRef.current = null;
          setLastLatency(secs);
          console.info(`[latency] speech end -> first reply audio: ${secs.toFixed(2)}s`);
        }
        speakingRef.current = true;
        toolPendingRef.current = false;
        setOrb("speaking");
        setActiveTool("");
        setVoiceStatus("Sahayak is speaking");
        player?.enqueue(event.data);
        return;
      }
      let msg: any;
      try {
        msg = JSON.parse(event.data);
      } catch {
        return;
      }
      if (msg.type === "ready") {
        setOrb("listening");
      } else if (msg.type === "transcript") {
        if (msg.role === "user" && msg.final && !speakingRef.current) setOrb("thinking");
        appendTranscript(msg.role, msg.text, Boolean(msg.final));
      } else if (msg.type === "tool_call") {
        toolPendingRef.current = true;
        setOrb("thinking");
        setActiveTool(TOOL_LABELS[String(msg.name)] ?? String(msg.name ?? ""));
        appendTranscript("tool", describeTool(msg.name, msg.args), true, String(msg.name));
      } else if (msg.type === "tool_result") {
        if (token) void fetchSnapshot(token);
      } else if (msg.type === "interrupted") {
        speakingRef.current = false;
        player?.interrupt();
        setOrb("listening");
        setVoiceStatus("Listening");
      } else if (msg.type === "turn_complete") {
        speakingRef.current = false;
        if (!toolPendingRef.current) {
          setOrb("listening");
          setVoiceStatus("Listening");
        }
      } else if (msg.type === "error") {
        toolPendingRef.current = false;
        console.error("[voice] server error:", msg.message);
        setVoiceStatus(`Something went wrong: ${msg.message}`);
      }
    };

    ws.onerror = () => console.error("[voice] websocket error (see the close code that follows)");

    ws.onclose = (ev) => {
      if (wsRef.current !== ws) return;
      console.warn("[voice] socket closed", ev.code, ev.reason, "micFrames sent:", micFrames);
      wsRef.current = null;
      void stopVoiceSession(
        ev.code === 1000 ? "Call ended. Tap the mic to talk again." : `Disconnected (code ${ev.code}). Tap the mic to reconnect.`
      );
    };
  };

  const sendChat = async (raw: string) => {
    const text = raw.trim();
    if (!text || !token || sendingChat) return;
    setChatInput("");
    appendTranscript("user", text, true);
    setSendingChat(true);
    try {
      const res = await fetch(`${HTTP_URL}/api/chat`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
        body: JSON.stringify({ message: text, session_id: chatSessionId }),
      });
      const data = await res.json();
      if (res.ok) {
        setChatSessionId(data.session_id);
        for (const tc of data.tool_calls || []) {
          appendTranscript("tool", describeTool(tc.name, tc.args), true, String(tc.name));
        }
        appendTranscript("assistant", data.reply, true);
        await fetchSnapshot(token);
      } else {
        appendTranscript("assistant", `Sorry, that didn't go through: ${data.detail || "request failed"}`, true);
      }
    } catch {
      appendTranscript("assistant", "Couldn't reach the bank server. Please try again.", true);
    } finally {
      setSendingChat(false);
    }
  };

  const handleSendChat = (e: React.FormEvent) => {
    e.preventDefault();
    void sendChat(chatInput);
  };

  const handleSimulate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!token || simLoading) return;
    setSimLoading(true);
    setSimNote("");
    try {
      const res = await fetch(`${HTTP_URL}/api/simulate-transaction`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
        body: JSON.stringify({
          amount: Number(simAmount),
          transaction_type: simType,
          description: simDesc,
          account_type: account,
          ...(role === "admin" && viewUser ? { user_id: viewUser } : {}),
        }),
      });
      if (res.ok) {
        const body = await res.json().catch(() => ({}));
        const failed = body?.result?.status === "error";
        setSimNote(
          failed
            ? String(body.result.error ?? "Transaction was not posted.")
            : `Posted ${simType} of ${formatINR(simAmount)} to your ${account} account.`
        );
        await fetchSnapshot(token);
      } else {
        setSimNote(`Transaction was not posted (error ${res.status}).`);
      }
    } finally {
      setSimLoading(false);
    }
  };

  const loaded = snapshot !== null;
  const txns = findList(snapshot?.transactions, ["transactions", "items", "rows"]).filter((t: any) => {
    const a = String(t?.account_type ?? t?.account ?? "").toLowerCase();
    return !a || !/saving|current/.test(a) || a.includes(account);
  });
  const fds = findList(snapshot?.fixed_deposits ?? snapshot?.fds, ["fixed_deposits", "fds", "items"]);
  const rds = findList(snapshot?.recurring_deposits ?? snapshot?.rds, ["recurring_deposits", "rds", "items"]);
  const loans = findList(snapshot?.active_loans ?? snapshot?.loans, ["active_loans", "loans", "items"]);

  const accountFor = (kind: AccountKind): any => {
    const found = extractAccounts(snapshot?.accounts?.[kind], kind === account ? snapshot?.balances : undefined);
    return found.find((a) => accType(a).includes(kind)) ?? (found.length === 1 && !accType(found[0]) ? found[0] : undefined);
  };
  const selectedAcc = loaded ? accountFor(account) : undefined;
  const selectedRaw = pick(selectedAcc, BALANCE_KEYS);
  const selectedBalance = selectedRaw === undefined ? undefined : Number(selectedRaw);
  const last4Of = (kind: AccountKind) => (loaded ? accLast4(accountFor(kind)) : undefined);
  const masked = (kind: AccountKind) => {
    const l4 = last4Of(kind);
    if (!l4) return "—";
    return revealDigits ? `XXXX XXXX ${l4}` : "XXXX XXXX ••••";
  };
  const anyLast4 = ACCOUNTS.some((a) => last4Of(a.kind) !== undefined);

  useEffect(() => {
    if (!snapshot) return undefined;
    const keys = findList(snapshot.transactions, ["transactions", "items", "rows"]).map(txKey);
    if (seenTxRef.current === null) {
      seenTxRef.current = new Set(keys);
      return undefined;
    }
    const seen = seenTxRef.current;
    const fresh = keys.filter((k) => !seen.has(k));
    if (fresh.length === 0) return undefined;
    fresh.forEach((k) => seen.add(k));
    setNewKeys(new Set(fresh));
    const id = window.setTimeout(() => setNewKeys(new Set()), 2600);
    return () => window.clearTimeout(id);
  }, [snapshot]);

  const fd0 = fds[0];
  const fdPrincipal = pick(fd0, ["principal_inr", "principal_amount", "principal", "amount"]);
  const fdRate = pick(fd0, ["interest_rate_pa", "interest_rate", "rate"]);
  const fdMaturity = pick(fd0, ["maturity_date"]);

  const rd0 = rds[0];
  const rdMonthly =
    pick(rd0, ["monthly_installment_inr", "monthly_installment", "monthly_amount", "installment_amount"]) ??
    pickNumLike(rd0, [/monthly/i, /installment/i]);
  const rdRate = pick(rd0, ["interest_rate_pa", "interest_rate", "rate"]);

  const loan0 = loans[0];
  const loanName = pick(loan0, ["loan_type", "type", "name"]);
  const loanOutstanding =
    pick(loan0, ["outstanding_balance_inr", "outstanding_amount", "outstanding_balance", "outstanding", "principal_inr"]) ??
    pickNumLike(loan0, [/outstanding/i, /remaining/i, /principal/i]);
  const loanEmi =
    pick(loan0, ["monthly_emi_inr", "emi_amount", "emi_inr", "emi", "monthly_emi"]) ?? pickNumLike(loan0, [/emi/i, /installment/i]);
  const loanDue = pick(loan0, ["next_due_date"]);
  const prettyLoan = (s: unknown) => {
    const t = String(s ?? "");
    return t ? t.charAt(0).toUpperCase() + t.slice(1).replace(/_/g, " ") + (/loan/i.test(t) ? "" : " loan") : "Loan";
  };
  const shortDate = (s: unknown) => {
    const d = parseDate(s);
    return d ? d.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" }) : "";
  };

  const viewingName = role === "admin" ? customers.find((c) => c.user_id === viewUser)?.name ?? "" : displayName;
  const accountLabel = ACCOUNTS.find((a) => a.kind === account)?.label ?? "";

  const busy = voiceActive || connecting;
  const micBg = orb === "speaking" ? "bg-[#0B7A45]" : busy ? "bg-[#B42318] hover:bg-[#8F1B12]" : "bg-[#0B4FB3] hover:bg-[#0B2A5B]";
  const statusText = orb === "thinking" ? `${activeTool || "Working on it"}… ${thinkSecs.toFixed(1)} s` : voiceStatus;

  const skeletonRow = (cols: number) => (
    <tr>
      {Array.from({ length: cols }).map((_, i) => (
        <td key={i} className={TD}>
          <div className="vb-skel h-4 w-full" />
        </td>
      ))}
    </tr>
  );

  return (
    <div className="vb min-h-screen bg-[#EEF2F8] text-[#111827]">
      <style>{`
        .vb{font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:1.45}
        .vb .tn{font-variant-numeric:tabular-nums}
        .vb-ring{position:absolute;inset:0;border-radius:9999px;border:2px solid #0B4FB3;animation:vb-ring 2s cubic-bezier(.2,0,0,1) infinite}
        .vb-ring2{animation-delay:1s}
        .vb-spin{animation:vb-spin 1.1s linear infinite}
        .vb-bar{width:4px;height:22px;background:#fff;animation:vb-bar .9s ease-in-out infinite}
        .vb-new td{animation:vb-hl 2.4s ease-out}
        .vb-skel{background:linear-gradient(90deg,#E5EAF2 25%,#D3DBE8 50%,#E5EAF2 75%);background-size:400px 100%;animation:vb-shimmer 1.4s linear infinite}
        @keyframes vb-ring{0%{transform:scale(1);opacity:.4}100%{transform:scale(1.45);opacity:0}}
        @keyframes vb-spin{to{transform:rotate(360deg)}}
        @keyframes vb-bar{0%,100%{transform:scaleY(.3)}50%{transform:scaleY(1)}}
        @keyframes vb-hl{from{background:#FFF3B0}to{background:transparent}}
        @keyframes vb-shimmer{0%{background-position:-200px 0}100%{background-position:200px 0}}
        @media (prefers-reduced-motion: reduce){.vb *{animation:none!important;transition:none!important}}
      `}</style>

      <header className="border-b-4 border-[#F2A900] bg-[#0B2A5B] text-white">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="flex h-11 w-11 items-center justify-center border-2 border-white bg-white text-[#0B2A5B]">
              <Landmark className="h-6 w-6" />
            </div>
            <div>
              <p className="text-[22px] font-bold leading-tight">VoiceBank</p>
              <p className="text-[12px] font-semibold leading-tight text-white/80">सहायक | Net Banking</p>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="hidden items-center gap-1.5 text-[13px] font-semibold md:inline-flex" title={`Signed in as ${userId}`}>
              <ShieldCheck className="h-4 w-4" />
              Secure session
            </span>
            <select value={role} onChange={(e) => void login(e.target.value as "customer" | "admin")} aria-label="Signed in as" className={HEADER_SELECT}>
              <option value="customer">Customer: Vivek Mane</option>
              <option value="admin">Bank officer</option>
            </select>
            <button
              onClick={() => token && void fetchSnapshot(token)}
              aria-label="Refresh accounts"
              className="inline-flex h-9 items-center gap-1.5 border border-white/60 bg-[#0B4FB3] px-3 text-[13px] font-semibold hover:bg-[#0A3F8F]"
            >
              <RefreshCw className={`h-4 w-4 ${loadingSnap ? "animate-spin" : ""}`} />
              Refresh
            </button>
          </div>
        </div>
        <nav className="bg-[#0B4FB3]">
          <div className="mx-auto flex max-w-7xl flex-wrap px-4 sm:px-6" role="tablist" aria-label="Accounts">
            {ACCOUNTS.map((a) => {
              const active = a.kind === account;
              return (
                <button
                  key={a.kind}
                  role="tab"
                  aria-selected={active}
                  onClick={() => switchAccount(a.kind)}
                  className={`border-r border-white/30 px-5 py-2.5 text-[14px] font-bold ${
                    active ? "bg-white text-[#0B2A5B]" : "text-white hover:bg-[#0A3F8F]"
                  }`}
                >
                  {a.label}
                </button>
              );
            })}
          </div>
        </nav>
      </header>

      {snapError && (
        <div role="alert" className="border-b-2 border-[#B42318] bg-[#FDECEA] px-4 py-2.5 text-center text-[14px] font-bold text-[#B42318]">
          {snapError}
        </div>
      )}

      <main className="mx-auto max-w-7xl space-y-5 px-4 py-5 sm:px-6">
        {role === "admin" && (
          <div className={`${PANEL} flex flex-wrap items-center gap-3 px-4 py-3`}>
            <span className="font-bold text-[#0B2A5B]">Bank officer view</span>
            <select
              value={viewUser}
              onChange={(e) => switchCustomer(e.target.value)}
              aria-label="Customer to open"
              className={`${INPUT} h-9`}
            >
              {customers.length === 0 && <option value="">No customers</option>}
              {customers.map((c) => (
                <option key={c.user_id} value={c.user_id}>
                  {c.name} ({c.user_id})
                </option>
              ))}
            </select>
            <span className="text-[#374151]">Customers can only open their own accounts. The server enforces this, not the assistant.</span>
          </div>
        )}

        <section className={PANEL}>
          <div className={`${PANEL_HEAD} flex items-center justify-between`}>
            <span>Account Summary{viewingName ? ` – ${viewingName}` : ""}</span>
            {anyLast4 && (
              <button type="button" onClick={() => setRevealDigits((v) => !v)} aria-pressed={revealDigits} className="inline-flex items-center gap-1.5 text-[13px] font-semibold hover:underline">
                {revealDigits ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                {revealDigits ? "Hide account numbers" : "Show account numbers"}
              </button>
            )}
          </div>
          <div className="overflow-x-auto">
            <table className="w-full border-collapse">
              <thead>
                <tr>
                  <th className={TH}>Account Type</th>
                  <th className={TH}>Account Number</th>
                  <th className={`${TH} text-right`}>Available Balance</th>
                </tr>
              </thead>
              <tbody>
                {ACCOUNTS.map((a) => {
                  const active = a.kind === account;
                  return (
                    <tr key={a.kind} className={active ? "bg-[#EAF1FC]" : ""}>
                      <td className={`${TD} font-bold`}>
                        <button onClick={() => switchAccount(a.kind)} className="font-bold text-[#0B4FB3] hover:underline">
                          {a.label}
                        </button>
                      </td>
                      <td className={`${TD} tn`}>{masked(a.kind)}</td>
                      <td className={`${TD} text-right`}>
                        {!loaded ? (
                          <div className="vb-skel ml-auto h-6 w-32" />
                        ) : active ? (
                          selectedAcc ? (
                            <BalanceFigure key={`${viewUser}-${account}`} value={selectedBalance} />
                          ) : (
                            <span className="font-bold">Not available</span>
                          )
                        ) : (
                          <button onClick={() => switchAccount(a.kind)} className="font-bold text-[#0B4FB3] hover:underline">
                            View balance
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>

        <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
          <section className="flex min-w-0 flex-col gap-5 lg:col-span-5">
            <div className={PANEL}>
              <div className={`${PANEL_HEAD} flex items-center justify-between`}>
                <span>Talk to Sahayak</span>
                <select
                  value={lang}
                  disabled={busy}
                  onChange={(e) => setLang(e.target.value as LangCode)}
                  aria-label="Conversation language"
                  className="h-8 border border-white/60 bg-[#0B2A5B] px-2 text-[13px] font-semibold text-white disabled:opacity-50"
                >
                  {LANGS.map((l) => (
                    <option key={l.code} value={l.code}>
                      {l.label}
                    </option>
                  ))}
                </select>
              </div>
              <div className="flex items-center gap-5 p-5">
                <div className="relative flex h-20 w-20 flex-none items-center justify-center">
                  {orb === "listening" && (
                    <>
                      <span className="vb-ring" />
                      <span className="vb-ring vb-ring2" />
                    </>
                  )}
                  {(orb === "thinking" || orb === "connecting") && (
                    <svg className="vb-spin absolute -inset-1" viewBox="0 0 100 100" aria-hidden="true">
                      <circle cx="50" cy="50" r="47" fill="none" stroke="#0B4FB3" strokeWidth="3" strokeDasharray="60 236" strokeLinecap="round" />
                    </svg>
                  )}
                  <button
                    onClick={() => (busy ? void stopVoiceSession() : void startVoiceSession())}
                    aria-label={busy ? "End voice call" : "Start voice call"}
                    className={`relative flex h-20 w-20 items-center justify-center rounded-full border-2 border-[#0B2A5B] text-white transition-colors focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-[#0B4FB3] ${micBg}`}
                  >
                    {orb === "speaking" ? (
                      <span className="flex h-8 items-center gap-1" aria-hidden="true">
                        {[0, 0.15, 0.3, 0.45].map((d) => (
                          <span key={d} className="vb-bar" style={{ animationDelay: `${d}s` }} />
                        ))}
                      </span>
                    ) : busy ? (
                      <Square className="h-6 w-6 fill-current" />
                    ) : (
                      <Mic className="h-8 w-8" />
                    )}
                  </button>
                </div>
                <div className="min-w-0 flex-1">
                  <p aria-live="polite" className="text-[16px] font-bold text-[#0B2A5B]">
                    {statusText}
                  </p>
                  <p className="mt-1 text-[13px] text-[#374151]">
                    {busy
                      ? "Speak naturally. Tap the red button to end the call."
                      : "Ask in English, Hindi or Marathi, like “Mera savings balance batao”."}
                  </p>
                  {lastLatency !== null && <p className="tn mt-1 text-[13px] font-semibold text-[#374151]">Replied in {lastLatency.toFixed(1)} s</p>}
                </div>
              </div>
            </div>

            <div className={`${PANEL} flex h-[520px] flex-col`}>
              <div className={`${PANEL_HEAD} flex items-center justify-between`}>
                <span>Conversation</span>
                {transcripts.length > 0 && (
                  <button onClick={() => setTranscripts([])} className="text-[13px] font-semibold hover:underline">
                    Clear
                  </button>
                )}
              </div>

              <div ref={chatListRef} className="min-h-0 flex-1 space-y-3 overflow-y-auto overflow-x-hidden bg-[#F7F9FC] px-4 py-4 text-[14px]">
                {transcripts.length === 0 && (
                  <div className="flex h-full flex-col items-center justify-center text-center">
                    <p className="font-bold text-[#0B2A5B]">No messages yet</p>
                    <p className="mt-1 max-w-xs text-[13px] text-[#374151]">Start a voice call, type a question below, or pick a suggestion.</p>
                  </div>
                )}
                {transcripts.map((item) =>
                  item.role === "tool" ? (
                    <div key={item.id} className="flex items-center gap-2 text-[13px] font-semibold text-[#374151]" title={item.tool}>
                      <CheckCircle2 className="h-4 w-4 flex-none text-[#0B7A45]" />
                      <span className="[overflow-wrap:anywhere]">{item.text}</span>
                    </div>
                  ) : (
                    <div key={item.id} className={`flex ${item.role === "user" ? "justify-end" : "justify-start"}`}>
                      <p
                        className={`max-w-[85%] border-2 px-3 py-2 [overflow-wrap:anywhere] ${
                          item.role === "user"
                            ? "border-[#0B2A5B] bg-[#0B4FB3] text-white"
                            : "border-[#8FA5C6] bg-white text-[#111827]"
                        }`}
                      >
                        {item.text}
                      </p>
                    </div>
                  )
                )}
              </div>

              <div className="border-t-2 border-[#0B2A5B] px-4 py-3">
                <div className="flex flex-wrap gap-2">
                  {SAMPLE_CHIPS.map((c) => (
                    <button
                      key={c.label}
                      type="button"
                      disabled={sendingChat || !token}
                      onClick={() => void sendChat(c.q)}
                      className="border border-[#0B2A5B] bg-white px-3 py-1 text-[13px] font-semibold text-[#0B2A5B] hover:bg-[#DCE7F7] disabled:opacity-50"
                    >
                      {c.label}
                    </button>
                  ))}
                </div>
                <form onSubmit={handleSendChat} className="mt-3 flex gap-2">
                  <input
                    type="text"
                    value={chatInput}
                    onChange={(e) => setChatInput(e.target.value)}
                    placeholder="Type your question"
                    aria-label="Type your question"
                    className={`${INPUT} min-w-0 flex-1`}
                  />
                  <button type="submit" disabled={sendingChat || !chatInput.trim()} aria-label="Send" className={`${BTN} inline-flex items-center`}>
                    <Send className="h-4 w-4" />
                  </button>
                </form>
              </div>
            </div>
          </section>

          <section className="flex min-w-0 flex-col gap-5 lg:col-span-7">
            <div className={PANEL}>
              <div className={PANEL_HEAD}>Deposits and Loans</div>
              <div className="overflow-x-auto">
                <table className="w-full border-collapse">
                  <thead>
                    <tr>
                      <th className={TH}>Product</th>
                      <th className={TH}>Details</th>
                      <th className={`${TH} text-right`}>Amount</th>
                    </tr>
                  </thead>
                  <tbody>
                    {!loaded ? (
                      <>
                        {skeletonRow(3)}
                        {skeletonRow(3)}
                        {skeletonRow(3)}
                      </>
                    ) : (
                      <>
                        <tr>
                          <td className={`${TD} font-bold`}>{`Fixed Deposit (${fds.length})`}</td>
                          <td className={`${TD} tn`}>
                            {fd0
                              ? `${fdRate !== undefined ? `${Number(fdRate).toFixed(2)}% p.a.` : ""}${fdMaturity ? `, matures ${shortDate(fdMaturity)}` : ""}`
                              : "No fixed deposits"}
                          </td>
                          <td className={`${TD} tn text-right font-bold`}>{fd0 ? formatINR(fdPrincipal) : "—"}</td>
                        </tr>
                        <tr>
                          <td className={`${TD} font-bold`}>{`Recurring Deposit (${rds.length})`}</td>
                          <td className={`${TD} tn`}>
                            {rd0 ? (rdRate !== undefined ? `${Number(rdRate).toFixed(2)}% p.a.` : "Active") : "No recurring deposits"}
                          </td>
                          <td className={`${TD} tn text-right font-bold`}>
                            {rd0 && rdMonthly !== undefined ? `${formatINR(rdMonthly)}/month` : rd0 ? "Active" : "—"}
                          </td>
                        </tr>
                        <tr>
                          <td className={`${TD} font-bold`}>{loan0 ? prettyLoan(loanName) : "Loans (0)"}</td>
                          <td className={`${TD} tn`}>
                            {loan0
                              ? `${loanOutstanding !== undefined ? `${formatINR(loanOutstanding)} outstanding` : ""}${loanDue ? `, next EMI ${shortDate(loanDue)}` : ""}`
                              : "No active loans"}
                          </td>
                          <td className={`${TD} tn text-right font-bold`}>
                            {loan0 && loanEmi !== undefined ? `EMI ${formatINR(loanEmi)}` : loan0 ? "Active" : "—"}
                          </td>
                        </tr>
                      </>
                    )}
                  </tbody>
                </table>
              </div>
            </div>

            <div className={PANEL}>
              <div className={`${PANEL_HEAD} flex items-center justify-between`}>
                <span>Recent Transactions</span>
                <span className="text-[13px] font-semibold">{accountLabel}</span>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full border-collapse">
                  <thead>
                    <tr>
                      <th className={TH}>Date</th>
                      <th className={TH}>Description</th>
                      <th className={TH}>Type</th>
                      <th className={`${TH} text-right`}>Amount</th>
                    </tr>
                  </thead>
                  <tbody>
                    {!loaded && (
                      <>
                        {skeletonRow(4)}
                        {skeletonRow(4)}
                        {skeletonRow(4)}
                      </>
                    )}
                    {loaded && txns.length === 0 && (
                      <tr>
                        <td colSpan={4} className={`${TD} py-6 text-center font-semibold text-[#374151]`}>
                          No transactions in this account yet. Post a demo transaction below to see one here.
                        </td>
                      </tr>
                    )}
                    {txns.slice(0, 8).map((t: any, idx: number) => {
                      const amt = Number(t.amount_inr ?? t.amount ?? 0);
                      const kind = String(t.type ?? t.txn_type ?? t.transaction_type ?? "").toLowerCase();
                      const isCredit = kind ? kind === "credit" : amt > 0;
                      const key = txKey(t);
                      const name = String(t.description || t.merchant || "Transaction");
                      const d = parseDate(rawDate(t));
                      return (
                        <tr key={`${key}-${idx}`} className={newKeys.has(key) ? "vb-new" : ""}>
                          <td className={`${TD} tn whitespace-nowrap`}>
                            <span className="font-semibold">{dateLabel(d, rawDate(t))}</span>
                            {d && <span className="block text-[12px] text-[#4B5563]">{timeLabel(d)}</span>}
                          </td>
                          <td className={TD}>
                            <span className="font-semibold">{cleanMerchant(name)}</span>
                            {t.category && <span className="block text-[12px] text-[#4B5563]">{String(t.category)}</span>}
                          </td>
                          <td className={`${TD} font-bold ${isCredit ? "text-[#0B7A45]" : "text-[#B42318]"}`}>{isCredit ? "Credit" : "Debit"}</td>
                          <td className={`${TD} tn whitespace-nowrap text-right font-bold ${isCredit ? "text-[#0B7A45]" : "text-[#B42318]"}`}>
                            {isCredit ? "+" : "−"}
                            {formatINR(Math.abs(amt))}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>

            <div className={PANEL}>
              <div className={PANEL_HEAD}>Demo Transaction</div>
              <div className="p-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <p className="text-[13px] text-[#374151]">Posts a real entry to the {account} account so you can ask Sahayak about it.</p>
                  <div className="flex flex-wrap gap-2">
                    {PRESETS.map((p) => (
                      <button
                        key={p.label}
                        type="button"
                        onClick={() => {
                          setSimType(p.t);
                          setSimAmount(p.a);
                          setSimDesc(p.d);
                        }}
                        className="border border-[#0B2A5B] bg-white px-3 py-1 text-[13px] font-semibold text-[#0B2A5B] hover:bg-[#DCE7F7]"
                      >
                        {p.label}
                      </button>
                    ))}
                  </div>
                </div>
                <form onSubmit={handleSimulate} className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-12">
                  <select value={simType} onChange={(e) => setSimType(e.target.value as "debit" | "credit")} aria-label="Transaction type" className={`${INPUT} sm:col-span-3`}>
                    <option value="debit">Debit</option>
                    <option value="credit">Credit</option>
                  </select>
                  <input
                    type="number"
                    min="1"
                    value={simAmount}
                    onChange={(e) => setSimAmount(e.target.value)}
                    placeholder="Amount in ₹"
                    aria-label="Amount in rupees"
                    className={`${INPUT} tn sm:col-span-3`}
                  />
                  <input
                    type="text"
                    value={simDesc}
                    onChange={(e) => setSimDesc(e.target.value)}
                    placeholder="Description"
                    aria-label="Description"
                    className={`${INPUT} sm:col-span-4`}
                  />
                  <button type="submit" disabled={simLoading || !Number(simAmount)} className={`${BTN} sm:col-span-2`}>
                    {simLoading ? "Posting…" : "Post"}
                  </button>
                </form>
                {simNote && <p className="mt-3 text-[13px] font-bold text-[#0B2A5B]">{simNote}</p>}
              </div>
            </div>
          </section>
        </div>
      </main>
    </div>
  );
}