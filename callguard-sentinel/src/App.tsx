import { useEffect, useRef, useState } from "react";
import {
  Activity,
  Check,
  Copy,
  Mic,
  MicOff,
  Phone,
  PhoneOff,
  ShieldCheck,
  Users,
} from "lucide-react";
import { LiveCall, type Reading } from "./live";
import "./sentinel.css";

const token = () =>
  Array.from(crypto.getRandomValues(new Uint8Array(24)), (n) =>
    n.toString(16).padStart(2, "0"),
  ).join("");
const clock = (s: number) =>
  [Math.floor(s / 60), s % 60].map((n) => String(n).padStart(2, "0")).join(":");

export default function App() {
  const [room, setRoom] = useState(() =>
    /^#[a-f0-9]{48}$/.test(location.hash) ? location.hash.slice(1) : token(),
  );
  const [language, setLanguage] = useState("auto");
  const [consent, setConsent] = useState(false);
  const [copied, setCopied] = useState(false);
  const [active, setActive] = useState(false);
  const [status, setStatus] = useState("Ready to join");
  const [monitor, setMonitor] = useState("Monitoring off");
  const [muted, setMuted] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const [events, setEvents] = useState<Reading[]>([]);
  const [engine, setEngine] = useState("Connecting to service");
  const call = useRef<LiveCall>();
  useEffect(() => {
    fetch("/api/config")
      .then((r) => r.json())
      .then((c) =>
        setEngine(
          "Whisper " +
            c.asr +
            (c.temporal
              ? " · MiniLM + GRU (experimental)"
              : c.trained
                ? " · Experimental ML"
                : " · Context rules"),
        ),
      )
      .catch(() => setEngine("Service unavailable"));
    const leave = () => call.current?.stop();
    window.addEventListener("pagehide", leave);
    return () => {
      window.removeEventListener("pagehide", leave);
      leave();
    };
  }, []);
  useEffect(() => {
    if (!status.startsWith("Connected")) return;
    const started = Date.now();
    const id = window.setInterval(
      () => setSeconds(Math.floor((Date.now() - started) / 1000)),
      500,
    );
    return () => clearInterval(id);
  }, [status]);
  const join = () => {
    setActive(true);
    setMuted(false);
    setEvents([]);
    setSeconds(0);
    setStatus("Connecting");
    setMonitor("Awaiting audio");
    const live = new LiveCall(
      setStatus,
      setMonitor,
      (r) => setEvents((old) => [...old.slice(-199), r]),
      (message) => {
        setStatus(message);
        setActive(false);
        setConsent(false);
        setMonitor("Monitoring off");
      },
    );
    call.current = live;
    void live.start(room, language);
  };
  const last = events[events.length - 1];
  const peak = last?.peak ?? 0;
  const alert = [...events]
    .reverse()
    .find((e) => e.score >= 50 && e.score === peak);
  const invite = location.origin + "/#" + room;
  const history = events.slice(-40);
  return (
    <main>
      <header>
        <ShieldCheck size={32} />
        CallGuard <span>Sentinel</span>
        <small>RESEARCH PREVIEW</small>
      </header>
      <div className="intro">
        <div>
          <label>VOICE SECURITY &nbsp; / &nbsp; 01</label>
          <h1>
            {active ? "Live call" : last ? "Call summary" : "Private call room"}
          </h1>
        </div>
        <span>{engine}</span>
      </div>
      <div className="grid">
        <section>
          <h2>
            <Users size={20} /> Two-person audio
          </h2>
          <div className="stage">
            <div className="orb">
              <Phone size={32} />
            </div>
            <strong role="status">{status}</strong>
            <time>{clock(seconds)}</time>
          </div>
          <div className="link">
            <input
              aria-label="Invitation link"
              value={invite}
              readOnly
              onFocus={(e) => e.target.select()}
            />
            <button
              onClick={async () => {
                try {
                  await navigator.clipboard.writeText(invite);
                  setCopied(true);
                } catch {
                  setStatus("Select and copy the invitation link");
                }
              }}
            >
              {copied ? <Check /> : <Copy />}
              {copied ? "Copied" : "Copy link"}
            </button>
          </div>
          <p>
            Share only with your guest. Anyone with this link can join an open
            seat.
          </p>
          {!active ? (
            <>
              <label className="lang">
                Guest speech
                <select
                  value={language}
                  onChange={(e) => setLanguage(e.target.value)}
                >
                  <option value="auto">Auto · Hinglish</option>
                  <option value="hi">Hindi · हिन्दी</option>
                  <option value="en">English</option>
                </select>
              </label>
              <label className="consent">
                <input
                  type="checkbox"
                  checked={consent}
                  onChange={(e) => setConsent(e.target.checked)}
                />
                I agree to both voices being sent to this server for live
                analysis. Transcripts appear on the other participant’s screen.
              </label>
              <button className="primary" disabled={!consent} onClick={join}>
                <Phone /> Join call
              </button>
              <button
                className="reset"
                onClick={() => {
                  setRoom(token());
                  setEvents([]);
                  setSeconds(0);
                  setCopied(false);
                  setConsent(false);
                  setStatus("Ready to join");
                  historyReset();
                }}
              >
                Clear session &amp; create new link
              </button>
            </>
          ) : (
            <div className="controls">
              <button
                onClick={() => {
                  call.current?.mute(!muted);
                  setMuted(!muted);
                }}
              >
                {muted ? <MicOff /> : <Mic />}
                {muted ? "Unmute" : "Mute"}
              </button>
              <button className="hang" onClick={() => call.current?.stop()}>
                <PhoneOff /> End call
              </button>
            </div>
          )}
        </section>
        <section className={peak >= 80 ? "high" : peak >= 50 ? "caution" : ""}>
          <h2>
            <Activity size={20} /> Risk monitor <small>{monitor}</small>
          </h2>
          <div className="score">
            {last ? peak : "–"}
            <span> / 100 &nbsp; Peak risk index</span>
          </div>
          <div role="alert">
            <b>
              {alert
                ? alert.reason
                : peak >= 50
                  ? "Earlier warning"
                  : last
                    ? "No strong pattern detected"
                    : "No assessment yet"}
            </b>
            <p>
              {peak >= 50
                ? "Pause before acting. Do not share codes or send money. Verify the caller independently."
                : "This experimental index is not a probability. Missed warnings are possible."}
            </p>
          </div>
          <div className="chart" aria-label="Recent risk scores">
            {Array.from({ length: 40 }, (_, i) => {
              const r = history[i + history.length - 40];
              return (
                <i
                  key={i}
                  title={r && clock(r.time) + " · " + r.score}
                  style={{
                    height: (r ? Math.max(5, r.score) : 3) + "%",
                    opacity: r ? 1 : 0.25,
                  }}
                />
              );
            })}
          </div>
          <footer>
            Last 40 speech windows{" "}
            <span>{last && last.ms + " ms server time"}</span>
          </footer>
          {last?.diagnostics && (
            <div style={{padding:"14px",border:"1px solid #8194aa55",borderRadius:14,marginTop:14}}>
              <strong>Stream health</strong>
              <p>Signal · {last.diagnostics.signal} · {last.diagnostics.skipped} skipped windows</p>
              <small>Server p95 · {last.diagnostics.p95} ms across up to 40 speech windows</small>
            </div>
          )}
          <h2>Evidence timeline</h2>
          <div className="timeline">
            {!last && (
              <p>
                English · हिन्दी · Hinglish
                <br />
                Speech cues will appear here during your call.
              </p>
            )}
            {[...events].reverse().map((r) => (
              <article key={r.time}>
                <footer>
                  {clock(r.time)} · {r.language.toUpperCase()}{" "}
                  <span>{r.score} / 100</span>
                </footer>
                {r.diagnostics && <small>
                  {r.diagnostics.reset && "Audio gap · context restarted · "}
                  {r.diagnostics.phase}
                  {r.diagnostics.since != null && " since " + clock(r.diagnostics.since)}
                </small>}
                <p>{r.text}</p>
                {r.evidence.map((e) => (
                  <em key={e}>{e}</em>
                ))}
              </article>
            ))}
          </div>
        </section>
      </div>
      <p>
        WebRTC with server relay fallback · In-app calls only · No server-side
        recording storage
      </p>
    </main>
  );
}
function historyReset() {
  window.history.replaceState(null, "", "/");
}
