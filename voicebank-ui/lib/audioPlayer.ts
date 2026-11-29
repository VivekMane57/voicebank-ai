// Plays 24 kHz mono PCM16 chunks from Gemini Live back-to-back, with barge-in support.
export class PcmAudioPlayer {
  private ctx: AudioContext | null = null;
  private nextStartTime = 0;
  private sources = new Set<AudioBufferSourceNode>();
  private readonly sampleRate: number;

  constructor(sampleRate = 24000) {
    this.sampleRate = sampleRate;
  }

  private ensureContext(): AudioContext {
    if (!this.ctx) {
      this.ctx = new AudioContext({ sampleRate: this.sampleRate });
    }
    if (this.ctx.state === "suspended") {
      void this.ctx.resume();
    }
    return this.ctx;
  }

  /** Call from a click handler so the browser lets the context play sound. */
  unlock(): void {
    this.ensureContext();
  }

  enqueue(pcm16Buffer: ArrayBuffer): void {
    const ctx = this.ensureContext();
    // PCM16 needs an even byte length; drop a stray trailing byte instead of throwing.
    const usable = pcm16Buffer.byteLength - (pcm16Buffer.byteLength % 2);
    if (usable === 0) return;
    const int16 = new Int16Array(pcm16Buffer, 0, usable / 2);

    const float32 = new Float32Array(int16.length);
    for (let i = 0; i < int16.length; i++) {
      float32[i] = int16[i] / 32768;
    }

    const audioBuffer = ctx.createBuffer(1, float32.length, this.sampleRate);
    audioBuffer.copyToChannel(float32, 0);

    const source = ctx.createBufferSource();
    source.buffer = audioBuffer;
    source.connect(ctx.destination);

    const now = ctx.currentTime;
    const startAt = Math.max(now + 0.02, this.nextStartTime);
    source.start(startAt);
    this.nextStartTime = startAt + audioBuffer.duration;

    this.sources.add(source);
    source.onended = () => {
      this.sources.delete(source);
    };
  }

  interrupt(): void {
    for (const src of this.sources) {
      try {
        src.stop();
      } catch {
        // already stopped
      }
    }
    this.sources.clear();
    if (this.ctx) {
      this.nextStartTime = this.ctx.currentTime;
    }
  }

  async close(): Promise<void> {
    this.interrupt();
    if (this.ctx) {
      const ctx = this.ctx;
      this.ctx = null;
      if (ctx.state !== "closed") await ctx.close();
    }
  }
}