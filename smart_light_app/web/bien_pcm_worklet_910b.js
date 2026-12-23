class BienPcmCapture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.samples = new Float32Array(Math.round(sampleRate * 6));
    this.offset = 0;
  }
  process(inputs) {
    if (this.offset >= Math.round(sampleRate * 6)) return false;
    const x = inputs[0]?.[0];
    if (!x) return true;
    const n = Math.min(x.length, this.samples.length - this.offset);
    this.samples.set(x.subarray(0, n), this.offset);
    this.offset += n;
    if (this.offset === this.samples.length) {
      this.port.postMessage(this.samples, [this.samples.buffer]);
      return false;
    }
    return true;
  }
}
registerProcessor('bien-pcm-capture-910b', BienPcmCapture);
