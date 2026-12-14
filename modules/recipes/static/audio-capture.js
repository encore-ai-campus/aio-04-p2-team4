// 완전한 WAV 파일로 전송하여 녹음 중 WEBM/MP4 조각의 디코딩 오류를 방지합니다.
export function encodeWav(samples,sampleRate,targetRate = 16000) {
  const ratio = sampleRate / targetRate;
  const count = Math.floor(samples.length / ratio);
  const buffer = new ArrayBuffer(44+count*2);
  const view = new DataView(buffer);
  const text = (offset,value) => [...value].forEach((char,i)=>view.setUint8(offset+i,char.charCodeAt(0)));
  text(0,'RIFF');view.setUint32(4,36+count*2,true);text(8,'WAVE');text(12,'fmt ');
  view.setUint32(16,16,true);view.setUint16(20,1,true);view.setUint16(22,1,true);
  view.setUint32(24,targetRate,true);view.setUint32(28,targetRate*2,true);
  view.setUint16(32,2,true);view.setUint16(34,16,true);text(36,'data');view.setUint32(40,count*2,true);
  for (let i=0;i<count;i++) {
    const start=Math.floor(i*ratio),end=Math.min(samples.length,Math.max(start+1,Math.floor((i+1)*ratio)));
    let sum=0;for(let n=start;n<end;n++) sum+=samples[n];
    const value=Math.max(-1,Math.min(1,sum/(end-start)));
    view.setInt16(44+i*2,value<0 ? value*32768 : value*32767,true);
  }
  return new Blob([buffer],{type:'audio/wav'});
}

export class PcmRecorder {
  constructor() {this.chunks=[];this.length=0;this.cancelled=false;}
  async start() {
    const AudioContext=window.AudioContext || window.webkitAudioContext;
    if (!AudioContext || !window.AudioWorkletNode || !navigator.mediaDevices?.getUserMedia) {
      throw new Error('실시간 음성 입력은 최신 Chrome 또는 Safari에서 localhost/HTTPS로 접속해 사용해 주세요.');
    }
    try {
      this.stream=await navigator.mediaDevices.getUserMedia({audio:{channelCount:1,echoCancellation:true,noiseSuppression:true}});
      if(this.cancelled) throw new Error('녹음이 취소됐어요.');
      this.context=new AudioContext();
      await this.context.audioWorklet.addModule('/api/recipes/page/pcm-worklet.js');
      if(this.cancelled) throw new Error('녹음이 취소됐어요.');
      this.node=new AudioWorkletNode(this.context,'recipe-pcm-capture');
      this.node.port.onmessage=event=>{
        if(event.data.type==='samples') {
          const samples=new Float32Array(event.data.buffer);
          this.chunks.push(samples);this.length+=samples.length;
        } else if(event.data.type==='flushed') this.flushed?.();
      };
      this.source=this.context.createMediaStreamSource(this.stream);
      this.source.connect(this.node);this.node.connect(this.context.destination);
      await this.context.resume();
    } catch(error) {this.cancel();throw error;}
  }
  snapshot() {
    const samples=new Float32Array(this.length);
    let offset=0;for(const chunk of this.chunks) {samples.set(chunk,offset);offset+=chunk.length;}
    return encodeWav(samples,this.context.sampleRate);
  }
  async stop() {
    await new Promise(resolve=>{
      const timeout=setTimeout(resolve,1000);
      this.flushed=()=>{clearTimeout(timeout);resolve();};
      this.node.port.postMessage({type:'flush'});
    });
    const result=this.snapshot();this.cancel();return result;
  }
  cancel() {
    this.cancelled=true;
    this.stream?.getTracks().forEach(track=>track.stop());
    this.source?.disconnect();this.node?.disconnect();
    if(this.context && this.context.state!=='closed') this.context.close().catch(()=>{});
  }
}
