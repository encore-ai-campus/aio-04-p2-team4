import {api} from './common.js';
import {PcmRecorder} from './audio-capture.js';

export class LiveVoiceInput {
  constructor({input,onPhase,onStatus,onError,onStart,createRecorder=()=>new PcmRecorder(),transcribe=null}) {
    Object.assign(this,{input,onPhase,onStatus,onError,onStart,createRecorder});
    this.state='idle';this.epoch=0;
    this.transcribe=transcribe || (async(blob,preview)=>{
      const form=new FormData();form.append('file',blob,'voice.wav');
      return api('/transcribe'+(preview ? '?preview=true' : ''),{method:'POST',body:form});
    });
  }
  phase(value) {this.state=value;this.onPhase(value);}
  clearTimers() {clearInterval(this.interval);clearTimeout(this.deadline);}
  async toggle() {
    if(this.state==='recording') return this.stop();
    if(this.state!=='idle') return;
    const epoch=++this.epoch;
    this.prefix=this.input.value.trim();this.phase('starting');this.onStart?.();
    this.recorder=this.createRecorder();
    try {
      await this.recorder.start();
      if(this.epoch!==epoch) {this.recorder.cancel();return;}
      this.started=Date.now();this.phase('recording');
      this.onStatus('듣고 있어요. 말씀이 입력창에 실시간으로 표시돼요. (최대 60초)');
      this.interval=setInterval(()=>this.preview(epoch),1500);
      this.deadline=setTimeout(()=>this.stop(),59000);
    } catch(error) {
      if(this.epoch!==epoch) return;
      this.recorder.cancel();this.phase('idle');
      this.onError(error.name==='NotAllowedError' ? '마이크 사용을 허용해 주세요.' : error.message);
    }
  }
  write(text) {
    if(!text?.trim()) return;
    this.input.value=[this.prefix,text.trim()].filter(Boolean).join(' ');
    this.input.dispatchEvent(new Event('input',{bubbles:true}));
    this.input.scrollTop=this.input.scrollHeight;
  }
  preview(epoch) {
    if(this.state!=='recording' || this.pending) return;
    const blob=this.recorder.snapshot();
    if(blob.size<=44) return;
    this.pending=(async()=>{
      try {
        const result=await this.transcribe(blob,true);
        if(this.state==='recording' && this.epoch===epoch) {
          this.write(result.text);
          this.onStatus('듣고 있어요. 다 말씀하셨으면 ‘녹음 마치기’를 눌러주세요.');
        }
      } catch(error) {
        if(this.state==='recording' && this.epoch===epoch && error.status!==429) {
          this.onStatus('중간 인식을 준비하고 있어요. 녹음을 마치면 전체 내용을 다시 확인해요.');
        }
      }
    })().finally(()=>{this.pending=null;});
  }
  async stop() {
    if(this.state!=='recording') return;
    const epoch=this.epoch;this.clearTimers();this.phase('finalizing');
    this.onStatus('마지막 내용을 확인하고 있어요…');
    try {
      const blob=await this.recorder.stop();
      if(this.pending) await this.pending;
      if(this.epoch!==epoch) return;
      if(Date.now()-this.started<500) {this.onStatus('조금 더 길게 말씀해 주세요.');return;}
      const result=await this.transcribe(blob,false);
      if(this.epoch!==epoch) return;
      this.write(result.text);
      this.onStatus('잘 들었어요. 내용을 확인하고 ‘레시피 찾기’를 눌러주세요.');
    } catch(error) {
      if(this.epoch===epoch) this.onStatus(error.message+' 입력창의 내용은 직접 수정할 수 있어요.');
    } finally {
      if(this.epoch===epoch) {this.phase('idle');this.input.focus();}
    }
  }
  cancel() {++this.epoch;this.clearTimers();this.recorder?.cancel();this.state='idle';}
}
