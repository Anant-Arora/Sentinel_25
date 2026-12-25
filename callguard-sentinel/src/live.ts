export type Reading = {
  diagnostics?: { phase: string; signal: string; skipped: number; reset: boolean; since: number | null; p95: number };
  time: number;
  score: number;
  peak: number;
  reason: string;
  evidence: string[];
  language: string;
  text: string;
  ms: number;
  level: "monitoring" | "caution" | "high";
};

export class LiveCall {
  private peer?: RTCPeerConnection;
  private mic?: MediaStream;
  private context?: AudioContext;
  private socket?: WebSocket;
  private node?: AudioWorkletNode;
  private player = new Audio();
  private closed = false;
  private negotiation?: number;
  private timer?: number;
  private pending: RTCIceCandidateInit[] = [];

  constructor(
    private state: (s: string) => void,
    private monitor: (s: string) => void,
    private result: (r: Reading) => void,
    private end: (s: string) => void,
  ) {}

  private watch() {
    window.clearTimeout(this.timer);
    this.timer = window.setTimeout(
      () => this.monitor("Analysis delayed"),
      10000,
    );
  }

  async start(room: string, language: string) {
    try {
      if (!window.isSecureContext) throw Error("HTTPS or localhost required");
      const context = (this.context = new AudioContext({ sampleRate: 16000 }));
      await context.resume();
      const media = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true },
        video: false,
      });
      if (this.closed) {
        media.getTracks().forEach((t) => t.stop());
        return;
      }
      this.mic = media;
      const config = await (await fetch("/api/config")).json();
      await context.audioWorklet.addModule("/pcm.js");
      if (this.closed) return;
      const pc = (this.peer = new RTCPeerConnection({
        iceServers: config.ice,
      }));
      const ws = (this.socket = new WebSocket(
        location.origin.replace(/^http/, "ws") + "/live",
      ));
      const send = (data: object) => {
        if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(data));
      };
      ws.binaryType = "arraybuffer";
      let relay = false;
      let playAt = 0;
      const frame = new Int16Array(48000);
      let offset = 0;
      const upload = (data: ArrayBuffer) => {
        if (ws.readyState === WebSocket.OPEN && ws.bufferedAmount < 192000)
          ws.send(data);
        else this.monitor("Analysis delayed");
      };
      const fallback = () => {
        if (!relay && !this.closed) send({ type: "relay" });
      };
      const arm = () => {
        clearTimeout(this.negotiation);
        this.negotiation = window.setTimeout(fallback, 8000);
      };
      const startRelay = () => {
        if (relay) return;
        relay = true;
        clearTimeout(this.negotiation);
        pc.close();
        this.player.srcObject = null;
        if (this.node) {
          this.node.port.onmessage = null;
          this.node.disconnect();
        }
        const node = (this.node = new AudioWorkletNode(context, "pcm", {
          processorOptions: { size: 640 },
        }));
        node.port.onmessage = (e) => upload(e.data);
        context
          .createMediaStreamSource(media)
          .connect(node)
          .connect(context.destination);
        this.state("Connected · server relay");
        this.monitor("Listening for speech");
        this.watch();
      };
      const receive = (data: ArrayBuffer) => {
        if (!relay || data.byteLength !== 1280) return;
        const block = new Int16Array(data);
        frame.set(block, offset);
        offset += block.length;
        if (offset === frame.length) {
          upload(frame.buffer);
          offset = 0;
        }
        const buffer = context.createBuffer(1, block.length, 16000);
        const output = buffer.getChannelData(0);
        block.forEach((sample, i) => (output[i] = sample / 32768));
        const source = context.createBufferSource();
        source.buffer = buffer;
        source.connect(context.destination);
        if (playAt < context.currentTime) playAt = context.currentTime + 0.08;
        if (playAt - context.currentTime > 0.5) return;
        source.start(playAt);
        playAt += buffer.duration;
      };
      media.getTracks().forEach((t) => {
        t.onended = () => this.stop("Microphone disconnected");
        pc.addTrack(t, media);
      });
      pc.onicecandidate = (e) => {
        if (e.candidate) send({ type: "candidate", value: e.candidate });
      };
      pc.onconnectionstatechange = () => {
        if (relay) return;
        if (pc.connectionState === "connected") {
          clearTimeout(this.negotiation);
          this.state("Connected");
          this.monitor("Listening for speech");
          this.watch();
        }
        if (["disconnected", "failed"].includes(pc.connectionState)) fallback();
      };
      pc.ontrack = ({ track }) => {
        if (relay) return;
        const stream = new MediaStream([track]);
        this.player.srcObject = stream;
        this.player.play().catch(() => this.stop("Audio playback blocked"));
        const node = (this.node = new AudioWorkletNode(context, "pcm"));
        context
          .createMediaStreamSource(stream)
          .connect(node)
          .connect(context.destination);
        node.port.onmessage = (e) => {
          if (pc.connectionState === "connected") upload(e.data);
        };
      };
      ws.onopen = () => send({ room, language, consent: true });
      ws.onclose = (e) =>
        this.stop(
          e.code === 4001
            ? "Peer left"
            : e.code === 4003
              ? "Room full"
              : "Connection ended",
        );
      let sequence = Promise.resolve();
      ws.onmessage = (e) => {
        sequence = sequence
          .then(async () => {
            if (this.closed) return;
            if (e.data instanceof ArrayBuffer) return receive(e.data);
            const event = JSON.parse(e.data);
            if (
              relay &&
              ["offer", "description", "candidate"].includes(event.type)
            )
              return;
            const describe = async () => {
              await pc.setLocalDescription();
              send({ type: "description", value: pc.localDescription });
            };
            switch (event.type) {
              case "waiting":
                this.state("Waiting for guest");
                break;
              case "relay":
                startRelay();
                break;
              case "offer":
                arm();
                await describe();
                break;
              case "description":
                arm();
                await pc.setRemoteDescription(event.value);
                for (const c of this.pending.splice(0))
                  await pc.addIceCandidate(c);
                if (event.value.type === "offer") await describe();
                break;
              case "candidate":
                if (pc.remoteDescription) await pc.addIceCandidate(event.value);
                else this.pending.push(event.value);
                break;
              case "result":
                this.watch();
                this.monitor(
                  event.ms > 3000 ? "Analysis delayed" : "Analyzing",
                );
                this.result(event);
                break;
              case "quiet":
                this.watch();
                this.monitor("Waiting for speech");
                break;
              case "overload":
                this.monitor("Audio skipped · server busy");
                break;
              case "unavailable":
                this.monitor("Analysis unavailable");
                break;
            }
          })
          .catch(() => this.stop("Call setup failed"));
      };
    } catch (e) {
      this.stop(e instanceof Error ? e.message : "Call setup failed");
    }
  }

  mute(value: boolean) {
    this.mic?.getTracks().forEach((t) => (t.enabled = !value));
  }

  stop(message = "Call ended") {
    if (this.closed) return;
    this.closed = true;
    clearTimeout(this.timer);
    clearTimeout(this.negotiation);
    this.node?.disconnect();
    this.socket?.close();
    this.peer?.close();
    this.mic?.getTracks().forEach((t) => t.stop());
    this.player.srcObject = null;
    void this.context?.close();
    this.end(message);
  }
}
