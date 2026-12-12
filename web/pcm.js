class Capture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.buf = new Int16Array(960);
    this.i = 0;
    this.phase = 0;
  }
  process(inputs) {
    const samples = inputs[0]?.[0];
    if (samples)
      for (const sample of samples) {
        this.phase += 24000;
        while (this.phase >= sampleRate) {
          this.phase -= sampleRate;
          this.buf[this.i++] = Math.max(
            -32768,
            Math.min(32767, Math.round(sample * 32767)),
          );
          if (this.i === 960) {
            this.port.postMessage(this.buf);
            this.i = 0;
          }
        }
      }
    return true;
  }
}
registerProcessor("capture", Capture);
