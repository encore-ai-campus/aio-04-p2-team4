"use strict";

function inventoryActionLabel(action) {
  return {cancelled:'요청 취소됨',superseded:'최신 요청에서 선택해 주세요.',continued:'아래의 최신 답변에서 계속해 주세요.',stale:'재고가 변경되었어요. 다시 요청해 주세요.'}[action.status] || '';
}

function renderChatInventoryEdit(bubble,action) {
  if (action.status==='completed') return;
  if (!['needs_target','needs_amount','confirm_delete'].includes(action.status)) {
    const note=document.createElement('p'); note.className='service-note'; note.textContent=inventoryActionLabel(action); bubble.append(note); return;
  }
  const context={user:authenticatedUser?.id,fridge:activeFridge,conversation:activeConversationId,version:conversationVersion};
  const root=document.createElement('form'); root.className='chat-expiry-form chat-inventory-edit'; root.dataset.inventoryAction=action.id; root.dataset.kind=action.kind;
  if (action.revision) root.dataset.revision=action.revision;
  const choices=document.createElement('div'); choices.className='chat-expiry-choices'; root.append(choices);
  const submit=body=>chooseChatInventoryExpiry(action.id,body,root,context);
  const button=(label,body)=>{ const el=document.createElement('button'); el.type='button'; el.className='button-text'; el.textContent=label; el.addEventListener('click',()=>submit(body)); choices.append(el); return el; };
  if (action.status==='needs_target') {
    for (const [index,item] of action.targets.entries()) button(`${index+1}. ${item.name} ${item.amount}${item.unit} · ${item.expiry || '소비기한 미등록'}`,{choice:'target',inventoryId:item.id});
  } else if (action.status==='confirm_delete') {
    button('삭제 확인',{choice:'confirm'});
  } else {
    const label=document.createElement('label'); label.textContent=`${{set:'변경할',increase:'늘릴',decrease:'줄일'}[action.mode]} 수량 (${action.target.unit})`;
    const input=document.createElement('input'); input.type='number'; input.name='amount'; input.min='0.001'; input.max='999999'; input.step='any'; input.required=true; input.value=action.mode==='set'?action.target.amount:''; label.append(input); choices.append(label);
    const save=document.createElement('button'); save.type='submit'; save.className='button-text'; save.textContent='수량 수정'; choices.append(save);
  }
  button('취소',{choice:'cancel'});
  const status=document.createElement('p'); status.className='status'; status.setAttribute('role','status'); root.append(status);
  root.addEventListener('submit',event=>{event.preventDefault(); if (root.reportValidity()) submit({choice:'amount',amount:Number(root.elements.amount.value)});});
  bubble.append(root); updateChatInventoryActions();
}

function renderInventoryDialogue(bubble,action) {
  if (action.status==='completed') return;
  if (!['needs_details','needs_quantity','pending','needs_target','needs_amount','confirm_delete'].includes(action.status)) {
    const note=document.createElement('p'); note.className='service-note'; note.textContent=inventoryActionLabel(action); bubble.append(note); return;
  }
  const context={user:authenticatedUser?.id,fridge:activeFridge,conversation:activeConversationId,version:conversationVersion};
  const root=document.createElement('form'); root.className='chat-expiry-form chat-dialogue-form'; root.dataset.inventoryAction=action.id; root.dataset.kind='dialogue'; root.dataset.revision=action.revision;
  const choices=document.createElement('div'); choices.className='chat-expiry-choices'; root.append(choices);
  for (const option of [...(action.options || []),{value:'cancel',label:'취소'}]) {
    const button=document.createElement('button'); button.type='button'; button.className='button-text'; button.textContent=option.label; button.dataset.expiryChoice=option.value;
    button.addEventListener('click',()=>chooseChatInventoryExpiry(action.id,{choice:option.value,...(option.inventoryId?{inventoryId:option.inventoryId}:{})},root,context)); choices.append(button);
  }
  const status=document.createElement('p'); status.className='status'; status.setAttribute('role','status'); root.append(status);
  root.addEventListener('submit',event=>event.preventDefault()); bubble.append(root); updateChatInventoryActions();
}
