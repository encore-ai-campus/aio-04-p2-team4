// 브라우저에서 마이크 PCM만 수집합니다. 출력은 무음으로 유지해 하울링을 방지합니다.
class RecipePcmCapture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.buffer = new Float32Array(4096);
    this.size = 0;
    this.port.onmessage = event => {
      if (event.data.type === 'flush') {
        this.flush();
        this.port.postMessage({type:'flushed'});
      }
    };
  }
  flush() {
    if (!this.size) return;
    const samples = this.buffer.slice(0,this.size);
    this.port.postMessage({type:'samples',buffer:samples.buffer},[samples.buffer]);
    this.size = 0;
  }
  process(inputs,outputs) {
    for (const output of outputs) for (const channel of output) channel.fill(0);
    const input = inputs[0]?.[0];
    if (input) for (const sample of input) {
      this.buffer[this.size++] = sample;
      if (this.size === this.buffer.length) this.flush();
    }
    return true;
  }
}
registerProcessor('recipe-pcm-capture',RecipePcmCapture);
