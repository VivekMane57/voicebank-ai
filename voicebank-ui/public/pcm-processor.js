// Captures mic audio, downsamples to 16 kHz mono PCM16 and posts 100 ms chunks
// (1600 samples = 3200 bytes) to the main thread.
class PcmCaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ratio = sampleRate / 16000; // e.g. 48000 -> 3, 44100 -> 2.756
    this.pos = 0;                    // fractional read position carried across blocks
    this.chunk = new Int16Array(1600);
    this.len = 0;
  }

  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (!ch) return true;

    let p = this.pos;
    while (p < ch.length) {
      // Average the input samples that fall in this output slot (simple anti-alias low-pass).
      const start = Math.floor(p);
      const end = Math.max(start + 1, Math.min(ch.length, Math.floor(p + this.ratio)));
      let sum = 0;
      for (let i = start; i < end; i++) sum += ch[i];
      const s = Math.max(-1, Math.min(1, sum / (end - start)));
      this.chunk[this.len++] = s < 0 ? s * 0x8000 : s * 0x7fff;

      if (this.len === this.chunk.length) {
        this.port.postMessage(this.chunk.buffer, [this.chunk.buffer]);
        this.chunk = new Int16Array(1600);
        this.len = 0;
      }
      p += this.ratio;
    }
    this.pos = p - ch.length;
    return true;
  }
}

registerProcessor("pcm-capture-processor", PcmCaptureProcessor);