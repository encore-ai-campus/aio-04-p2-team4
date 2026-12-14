/* Keep menu sheets, composers, voice and examples; share the conversation. */
window.mountUnifiedChatHost = function(options={}) {
  const surface=options.surface || (location.pathname.includes('/budget/')?'budget':'shopping');
  const budget=surface==='budget';
  const sheet=options.sheet || document.getElementById(budget?'agent-sheet':'chat-sheet');
  const log=options.log || document.getElementById(budget?'agent-log':'chat-log');
  const form=options.form || document.getElementById(budget?'agent-form':'chat-form');
  const input=options.input || document.getElementById(budget?'agent-text':'chat-input');
  if (!sheet || !log || !form || !input) return;
  const send=form.querySelector('[type=submit]');
  const originalSend=send.textContent;
  let frame=null,ready=false,busy=false,canStop=false,pendingVoice=false;
  const post=data=>frame?.contentWindow.postMessage(data,location.origin);
  const update=()=>{
    input.disabled=!ready || busy;send.disabled=!ready || (busy && !canStop);
    send.type=canStop?'button':'submit';send.textContent=canStop?'중지':originalSend;
    send.setAttribute('aria-label',canStop?'답변 생성 중지':'보내기');
  };
  const install=()=>{
    if (sheet.hidden) return;
    if (!frame) {
      frame=document.createElement('iframe');frame.title='에이밀 공통 채팅';
      frame.src='/aimeal/?chat_embed=1&native_composer=1&surface='+surface+'#chat';
      frame.allow='microphone; camera';
      frame.style.cssText='width:100%;height:clamp(220px,50dvh,520px);border:0;display:block;background:transparent';
      log.replaceChildren(frame);update();
    } else if (!busy && ready) {ready=false;update();post({type:'aimeal-chat-refresh'});}
  };
  new MutationObserver(install).observe(sheet,{attributes:true,attributeFilter:['hidden']});
  // Capture before the old module listener; one turn has one execution path.
  form.addEventListener('submit',event=>{
    event.preventDefault();event.stopImmediatePropagation();
    const text=input.value.trim();if (!text || !ready || busy) return;
    input.value='';busy=true;update();post({type:'aimeal-chat-send',text});
  },true);
  send.addEventListener('click',event=>{
    if (!busy || !canStop) return;
    event.preventDefault();event.stopImmediatePropagation();post({type:'aimeal-chat-stop'});
  },true);
  window.addEventListener('message',event=>{
    if (!frame || event.source!==frame.contentWindow || event.origin!==location.origin) return;
    if (event.data?.type==='aimeal-chat-state') {
      const wasBusy=busy;
      ready=event.data.ready===true;busy=event.data.busy===true;canStop=event.data.canStop===true;update();
      if (pendingVoice && ready && !busy) {pendingVoice=false;post({type:'aimeal-chat-voice'});}
      if (wasBusy && !busy) options.onSettled?.();
      if (!busy && !input.value && typeof event.data.draft==='string') input.value=event.data.draft.slice(0,input.maxLength>0?input.maxLength:500);
      const badge=options.badge || document.getElementById('pending-badge');
      if (badge) {badge.hidden=!event.data.pending;badge.textContent='확인 대기 '+event.data.pending;}
    }
    if (event.data?.type==='aimeal-chat-changed') {
      window.dispatchEvent(new Event('aimeal-data-changed'));
      options.onChanged?.();
    }
  });
  install();
  return {refresh:install,
    voice:()=>{if (ready && !busy) post({type:'aimeal-chat-voice'});else if (!ready) pendingVoice=true;},
    stopVoice:()=>{pendingVoice=false;post({type:'aimeal-chat-voice-cancel'});}};
};
window.mountUnifiedChatHost();
