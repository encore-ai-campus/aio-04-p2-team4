"use strict";

const restoringExpiryQuestions=new Set();

async function restoreChatExpiryQuestion(items) {
  const item=items.at(-1);
  if (!item || item.role!=='assistant' || chatPending) return;
  let answer;
  try { answer=JSON.parse(item.content); } catch { return; }
  if (answer.inventoryAction || answer.registrationError || !/(소비기한|유통기한).{0,35}(알려|선택|어떻게|언제|날짜)/s.test(answer.text || '') || ['generating','stopped','interrupted'].includes(answer.status)) return;
  const context={user:authenticatedUser?.id,fridge:activeFridge,conversation:activeConversationId,version:conversationVersion};
  const key=[context.user,context.fridge,context.conversation,item.id].join(':');
  if (restoringExpiryQuestions.has(key)) return;
  restoringExpiryQuestions.add(key);
  const current=()=>authenticatedUser?.id===context.user && activeFridge===context.fridge && activeConversationId===context.conversation && conversationVersion===context.version && !chatPending;
  try {
    const result=await api('/api/fridges/'+context.fridge+'/conversations/'+context.conversation+'/inventory-actions/restore','POST',{messageId:item.id});
    if (!current() || !result.answer) return;
    const old=document.querySelector('#conversation [data-message-id="'+item.id+'"]');
    if (!old) return;
    const replacement=appendChat('assistant',result.answer,item.created_at);
    replacement.dataset.messageId=item.id; old.replaceWith(replacement);
    if (result.answer.inventoryAction) reconcileChatInventoryActions(result.answer.inventoryAction);
    scrollChatToLatest();
  } catch (error) {
    if (current()) notify('소비기한 선택지를 불러오지 못했어요. '+error.message);
  } finally { restoringExpiryQuestions.delete(key); }
}

async function refreshChatInventoryState(context) {
  const data=await api('/api/fridges/'+context.fridge+'/state?month='+selectedMonth);
  if (authenticatedUser?.id===context.user && activeFridge===context.fridge) applyState(data);
}

function updateChatInventoryActions() {
  for (const root of document.querySelectorAll('.chat-expiry-form')) {
    for (const control of root.querySelectorAll('button,input')) control.disabled=chatPending || conversationLoading;
  }
}

function reconcileChatInventoryActions(action) {
  for (const root of document.querySelectorAll('.chat-expiry-form')) {
    const same=root.dataset.inventoryAction===action.id;
    const active=['pending','needs_target','needs_amount','confirm_delete','needs_details'];
    if (same && active.includes(action.status) && (!action.revision || root.dataset.revision===String(action.revision)) || !same && action.status==='cancelled') continue;
    if (same && action.status==='completed') { root.remove(); continue; }
    const note=document.createElement('p'); note.className='service-note';
    note.textContent=same ? inventoryActionLabel(active.includes(action.status)?{...action,status:'continued'}:action) : '최신 요청에서 선택해 주세요.';
    root.replaceWith(note);
  }
}

function renderChatInventoryAction(bubble,action) {
  if (action.status==='completed') return;
  if (action.kind==='dialogue') return renderInventoryDialogue(bubble,action);
  if (action.kind) return renderChatInventoryEdit(bubble,action);
  if (action.status==='needs_quantity') return;
  if (action.status!=='pending') {
    const status=document.createElement('p'); status.className='service-note';
    status.textContent={cancelled:'등록 취소됨',superseded:'새 등록 요청에서 선택해 주세요.'}[action.status] || '';
    bubble.append(status); return;
  }
  const context={user:authenticatedUser?.id,fridge:activeFridge,conversation:activeConversationId,version:conversationVersion};
  const root=document.createElement('form'); root.className='chat-expiry-form';
  root.dataset.inventoryAction=action.id;
  if (action.revision) root.dataset.revision=action.revision;
  root.innerHTML='<div class="chat-expiry-choices"></div><p class="status" role="status"></p>';
  const choices=action.options || [
    {value:'days_3',label:'3일 후'},{value:'days_7',label:'7일 후'},
    {value:'days_14',label:'14일 후'},{value:'days_21',label:'21일 후(냉장보관이면 보통 21일)'},{value:'none',label:'미등록'}
  ];
  for (const {value:choice,label} of choices) {
    const button=document.createElement('button'); button.type='button'; button.className='button-text'; button.dataset.expiryChoice=choice; button.textContent=label;
    button.addEventListener('click',() => {
      if (chatPending || conversationLoading) return;
      chooseChatInventoryExpiry(action.id,{choice},root,context);
    });
    root.querySelector('.chat-expiry-choices').append(button);
  }
  root.addEventListener('submit',event => event.preventDefault());
  bubble.append(root); updateChatInventoryActions();
}

async function chooseChatInventoryExpiry(id,body,root,context) {
  if (root.dataset.revision) body={...body,revision:Number(root.dataset.revision)};
  context={...context,version:conversationVersion};
  const current=()=>authenticatedUser?.id===context.user && activeFridge===context.fridge && activeConversationId===context.conversation && conversationVersion===context.version;
  if (!current() || chatPending || conversationLoading) return;
  setChatPending(true); $('#chat-status').textContent=body.choice==='cancel'?'요청을 취소하고 있어요…':root.dataset.kind?'냉장고 변경을 확인하고 있어요…':'선택한 소비기한으로 냉장고에 등록하고 있어요…';
  try {
    const result=await api('/api/fridges/'+context.fridge+'/conversations/'+context.conversation+'/inventory-actions/'+id,'POST',body);
    if (!current()) return;
    const history=await api('/api/fridges/'+context.fridge+'/chat?conversationId='+context.conversation);
    if (!current()) return;
    displayConversationMessages(history.items);
    if (result.inventoryChanged) await refreshChatInventoryState(context);
    if (current()) { await refreshConversationList(); scrollChatToLatest(); }
  } catch (error) {
    if (current() && root.isConnected) root.querySelector('.status').textContent=assistantDisplayText('처리 결과를 확인하지 못했어요. '+error.message+' 다시 선택해도 중복 처리되지 않아요.');
  } finally {
    if (current()) { setChatPending(false); updateChatInventoryActions(); }
  }
}
