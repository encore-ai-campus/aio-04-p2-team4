"use strict";

function chatDataChanged(result) {
  if (!result.commerceChanged && !result.inventoryChanged) return;
  if (window.parent!==window) window.parent.postMessage({type:'aimeal-chat-changed'},location.origin);
}

function postUnifiedChatState() {
  if (window.parent===window) return;
  window.parent.postMessage({type:'aimeal-chat-state',ready:!!authenticatedUser && !!activeFridge && !conversationLoading,
    busy:chatPending,canStop:!!activeChatStream && chatPending && !activeChatStream.finished,
    draft:question.value,pending:document.querySelectorAll('.chat-domain-form,.chat-expiry-form').length},location.origin);
}

function renderDomainAction(bubble,content) {
  const action=content.domainChoices?.length ? {id:content.domainChoiceId,status:'pending',choices:content.domainChoices} : content.domainAction;
  if (!action || action.status!=='pending') return;
  const form=document.createElement('div');form.className='chat-domain-form';form.dataset.domainAction=action.id;
  const context={user:authenticatedUser?.id,fridge:activeFridge,conversation:content.conversationId||activeConversationId};
  const options=action.choices ? action.choices.map(item=>['target',item.label,item.id]) : [['confirm','확인하고 반영'],['cancel','취소']];
  for (const [choice,label,itemId] of options) {
    const button=document.createElement('button');button.type='button';button.className='button-text';button.textContent=label;
    button.addEventListener('click',async()=>{
      if (chatPending || context.user!==authenticatedUser?.id || context.fridge!==activeFridge || context.conversation!==activeConversationId) return;
      setChatPending(true);const version=conversationVersion;
      for (const control of form.querySelectorAll('button')) control.disabled=true;
      const current=()=>version===conversationVersion && context.user===authenticatedUser?.id && context.fridge===activeFridge && context.conversation===activeConversationId;
      try {
        const result=await api('/api/fridges/'+context.fridge+'/conversations/'+context.conversation+'/domain-actions/'+action.id,'POST',{choice,...(itemId?{itemId}:{})});
        if (!current()) return;
        const history=await api('/api/fridges/'+context.fridge+'/chat?conversationId='+context.conversation);
        if (!current()) return;
        displayConversationMessages(history.items);chatDataChanged(result);await refreshConversationList();
        scrollChatToLatest();
      } catch(error) { if (current()) notify(assistantDisplayText(error.message)); }
      finally { if (current()) {setChatPending(false);for (const control of form.querySelectorAll('button')) control.disabled=false;} }
    });form.append(button);
  }
  bubble.append(form);
}

function reconcileDomainActions(result) {
  if (result.domainAction?.status==='pending') return;
  for (const root of document.querySelectorAll('[data-domain-action]')) {
    if (root.dataset.domainAction===result.domainAction?.id) root.remove();
  }
}

// Use the menu-style direct microphone button without changing the home landing form.
const menuVoice=document.createElement('button');
menuVoice.type='button';menuVoice.className='chat-menu-voice';menuVoice.setAttribute('aria-label','음성으로 입력');
const voiceIcon=document.querySelector('#ask [data-panel="voice"] svg');
if (voiceIcon) menuVoice.append(voiceIcon.cloneNode(true));
menuVoice.addEventListener('click',()=>openVoiceInput());
document.getElementById('question').before(menuVoice);

if (new URLSearchParams(location.search).get('chat_embed')==='1' && window.parent!==window) {
  document.body.classList.add('chat-embedded');
  if (new URLSearchParams(location.search).get('native_composer')==='1') document.body.classList.add('chat-native-composer');
  let pendingVoice=false;
  window.addEventListener('aimeal-chat-ready',()=>{postUnifiedChatState();if (pendingVoice) {pendingVoice=false;openVoiceInput();}});
  window.addEventListener('message',event=>{
    if (event.source!==window.parent || event.origin!==location.origin) return;
    if (event.data?.type==='aimeal-chat-send' && typeof event.data.text==='string') {
      submitQuery(event.data.text).finally(postUnifiedChatState);
    } else if (event.data?.type==='aimeal-chat-stop') {
      if (activeChatStream) {activeChatStream.stopRequested=true;requestChatStop(activeChatStream).finally(postUnifiedChatState);}
    } else if (event.data?.type==='aimeal-chat-voice') {
      if (authenticatedUser) openVoiceInput();else pendingVoice=true;
    } else if (event.data?.type==='aimeal-chat-voice-cancel') {
      pendingVoice=false;stopVoiceCapture();
      if (location.hash==='#voice') navigate('chat');
    } else if (event.data?.type==='aimeal-chat-refresh' && !chatPending) sessionBootstrap().catch(error=>notify(error.message)).finally(postUnifiedChatState);
  });
  document.addEventListener('click',event=>{
    const target=event.target.closest('[data-panel],[data-recipe]');
    if (!target) return;
    const panel=target.dataset.panel;
    const url=target.dataset.recipe ? '/api/recipes/page/detail/'+encodeURIComponent(target.dataset.recipe)+'?fridge_id='+encodeURIComponent(activeFridge) : teamPages[panel];
    if (url) { event.preventDefault();event.stopImmediatePropagation();window.parent.location.href=url; }
  });
  new MutationObserver(postUnifiedChatState).observe(document.getElementById('conversation'),{childList:true,subtree:true});
}
