// The audio context resamples to 16 kHz before the worklet runs.
class PCM extends AudioWorkletProcessor {
  constructor(options) {
    super();
    this.buffer = new Int16Array(options.processorOptions?.size || 48000);
    this.index = 0;
  }
  process(inputs) {
    const channel = inputs[0]?.[0];
    if (channel)
      for (const value of channel) {
        this.buffer[this.index++] = Math.round(
          Math.max(-1, Math.min(1, value)) * 32767,
        );
        if (this.index === this.buffer.length) {
          const size = this.buffer.length;
          this.port.postMessage(this.buffer.buffer, [this.buffer.buffer]);
          this.buffer = new Int16Array(size);
          this.index = 0;
        }
      }
    return true;
  }
}
registerProcessor("pcm", PCM);
