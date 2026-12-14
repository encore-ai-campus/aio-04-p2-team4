// 프로젝트 루트에서: node modules/recipes/tests/live_voice_test.mjs
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import vm from 'node:vm';
import {encodeWav} from '../static/audio-capture.js';
import {LiveVoiceInput} from '../static/live-voice.js';

const wav=await encodeWav(new Float32Array(48000).fill(.5),48000).arrayBuffer();
const header=new DataView(wav);
assert.equal(wav.byteLength,32044);
assert.equal(header.getUint32(24,true),16000);
assert.equal(header.getUint16(22,true),1);
assert.equal(header.getUint16(34,true),16);
assert.equal(header.getInt16(44,true),16383);

let Capture;
const messages=[];
class Processor {constructor(){this.port={postMessage:value=>messages.push(value)};}}
const scope={AudioWorkletProcessor:Processor,Float32Array,registerProcessor:(name,type)=>{Capture=type;}};
vm.runInNewContext(await readFile(new URL('../static/pcm-worklet.js',import.meta.url),'utf8'),scope);
const processor=new Capture();
const output=new Float32Array(128).fill(1);
for(let i=0;i<33;i++) processor.process([[new Float32Array(128).fill(.25)]],[[output]]);
processor.port.onmessage({data:{type:'flush'}});
assert.deepEqual(messages.map(m=>m.type),['samples','samples','flushed']);
assert.equal(new Float32Array(messages[0].buffer).length,4096);
assert.equal(new Float32Array(messages[1].buffer).length,128);
assert(output.every(value=>value===0));

function fixture(transcribe) {
  const input={value:'',scrollHeight:1,dispatchEvent(){},focus(){}};
  const phases=[];
  const recorder={async start(){},snapshot(){return new Blob(['audio data'.repeat(20)]);},async stop(){return this.snapshot();},cancel(){}};
  const voice=new LiveVoiceInput({input,transcribe,createRecorder:()=>recorder,onPhase:phase=>phases.push(phase),onStatus(){},onError:message=>{throw Error(message);}});
  return {input,phases,voice};
}

// 녹음을 끝내기 전에 입력창이 바뀌고, 마지막에는 최종 문장으로 확정됩니다.
const flags=[];
const first=fixture(async(_,preview)=>{flags.push(preview);return {text:preview ? '토마토와 계란' : '토마토와 계란으로 레시피 추천해줘.'};});
try {
  await first.voice.toggle();
  first.voice.started=Date.now()-1000;
  first.voice.preview(first.voice.epoch);
  await first.voice.pending;
  assert.equal(first.voice.state,'recording');
  assert.equal(first.input.value,'토마토와 계란');
  await first.voice.stop();
  assert.equal(first.input.value,'토마토와 계란으로 레시피 추천해줘.');
  assert.deepEqual(flags,[true,false]);
  assert.equal(first.voice.state,'idle');
} finally {first.voice.cancel();}

// 느린 중간 응답을 중복 요청하거나 최종 문장 뒤에 덮어쓰지 않습니다.
let finishPreview,calls=0;
const second=fixture(async(_,preview)=>{calls++;if(preview) return new Promise(resolve=>{finishPreview=resolve;});return {text:'최종 문장'};});
try {
  await second.voice.toggle();second.voice.started=Date.now()-1000;
  second.voice.preview(second.voice.epoch);second.voice.preview(second.voice.epoch);
  assert.equal(calls,1);
  const stopped=second.voice.stop();
  finishPreview({text:'오래된 중간 문장'});
  await stopped;
  assert.equal(second.input.value,'최종 문장');assert.equal(calls,2);
} finally {second.voice.cancel();}

// 페이지를 떠난 뒤 늦게 도착한 응답은 입력창을 변경하지 않습니다.
let late;
const third=fixture(()=>new Promise(resolve=>{late=resolve;}));
try {
  await third.voice.toggle();third.voice.preview(third.voice.epoch);
  const pending=third.voice.pending;third.voice.cancel();late({text:'취소 후 응답'});await pending;
  assert.equal(third.input.value,'');
} finally {third.voice.cancel();}
console.log('WAV conversion, worklet flush, live text before stop, final text, serialization and cancellation: passed');
