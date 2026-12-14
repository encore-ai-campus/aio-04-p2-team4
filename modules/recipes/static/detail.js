import {api,element,addImage,number} from './common.js';
const $ = id=>document.getElementById(id);
const fridgeId=new URLSearchParams(location.search).get('fridge_id');
if (fridgeId && /^[0-9a-f-]{36}$/i.test(fridgeId)) {
  for (const link of document.querySelectorAll('a[href="/api/recipes/page"]')) link.href='/api/recipes/page?fridge_id='+encodeURIComponent(fridgeId);
}
let current=null;
async function load() {
  const id=location.pathname.split('/').filter(Boolean).pop();
  try {
    const recipe=await api('/'+encodeURIComponent(id));
    current=recipe;
    document.title=`${recipe.title} · aimeal`;
    $('recipe-title').textContent=recipe.title;
    addImage($('cover'),recipe.cover_small_source_url,recipe.title,{eager:true});
    for(const label of [recipe.dish_type,recipe.cooking_method].filter(Boolean)) $('classifications').append(element('span','tag',label));
    $('ingredients').textContent=recipe.ingredients_raw || '등록된 재료 정보가 없어요.';
    $('serving').textContent=recipe.serving_weight_g == null ? '중량 정보 없음' : `표시 중량 ${number(recipe.serving_weight_g)} g`;
    for(const [name,key,unit] of [['열량','energy_kcal','kcal'],['탄수화물','carbohydrate_g','g'],['단백질','protein_g','g'],['지방','fat_g','g'],['나트륨','sodium_mg','mg']]) {
      const item=element('div'),value=element('dd','',number(recipe[key]));
      if(recipe[key]!=null) value.append(element('small','',unit));
      item.append(element('dt','',name),value);$('nutrition').append(item);
    }
    // 서버에서 정렬하지만 클라이언트도 원본 단계 번호 순서를 보장합니다.
    for(const step of [...recipe.steps].sort((a,b)=>a.source_step_no-b.source_step_no)) {
      const row=element('section','step'),text=element('div','step-text'),image=element('div','step-image');
      text.append(element('span','step-number',`STEP ${String(step.source_step_no).padStart(2,'0')}`),element('p','',step.instruction || '단계 이미지를 참고해 주세요.'));
      addImage(image,step.source_image_url,`${recipe.title} ${step.source_step_no}단계`);
      row.append(text,image);$('steps').append(row);
    }
    if(!recipe.steps.length) $('steps').append(element('p','quiet','등록된 조리 단계가 없어요.'));
    if(recipe.sodium_reduction_tip) {$('tip-section').hidden=false;$('tip').textContent=recipe.sodium_reduction_tip;}
    $('detail-feedback').hidden=true;$('recipe').hidden=false;
    await loadIngredientAvailability();
  } catch(error) {$('detail-feedback').textContent=error.message;}
}
load();
// ---- 장보기에 담기 · 조리 완료 (2026-12-11) ----
const compact=text=>String(text||'').replace(/\s+/g,'');
function recipeNames(raw) {
  // 재료 원문 "두부 100g, 대파(10g) 약간" → ["두부","대파"] (대략적인 분리, 사용자가 체크해서 고름)
  const names=String(raw||'').split(/[,\n·]/).map(part=>part.replace(/^[^:：]*[:：]/,'').trim().replace(/^(주재료|부재료|재료|육수|양념장|양념|소스|드레싱|고명|장식)\s+/,'').replace(/\([^)]*\)|\[[^\]]*\]/g,'')
    .replace(/[\d½¼¾⅓⅔./~-]+.*$/,'').replace(/(약간|적당량|조금|少々)$/,'').trim()).filter(name=>name.length>=1&&name.length<=20);
  return [...new Set(names)];
}
async function request(url,options={}) {
  const response=await fetch(url,{credentials:'same-origin',cache:'no-store',...options});
  let data=null;try{data=await response.json();}catch{}
  if(!response.ok) {
    const error=new Error(typeof data?.detail==='string'?data.detail:(response.status===401?'로그인 후 이용해 주세요.':'요청을 처리하지 못했어요. 잠시 후 다시 시도해 주세요.'));
    error.status=response.status;throw error;
  }
  return data;
}
function status(text) {$('action-status').hidden=!text;$('action-status').textContent=text||'';}
let actionUserId=null;
let currentAvailability=null;
async function loadIngredientAvailability() {
  const root=$('ingredient-availability');
  if (!root) return;
  currentAvailability=null;
  root.replaceChildren(element('p','quiet','보유 재료를 확인하고 있어요…'));
  try {
    const fid=await actionFridge();
    const data=await request('/api/recipes/'+encodeURIComponent(current.recipe_id||current.id)+'/ingredient-availability?'+new URLSearchParams({fridge_id:fid}));
    if (data.fridge_id!==fid || data.recipe_id!==(current.recipe_id||current.id) ||
        !Number.isInteger(data.mapped_count) || !Array.isArray(data.owned_ingredients) || !Array.isArray(data.missing_ingredients) ||
        ![...data.owned_ingredients,...data.missing_ingredients].every(name=>typeof name==='string')) {
      throw new Error('재료 정보를 확인하지 못했어요. 잠시 후 다시 시도해 주세요.');
    }
    root.replaceChildren();
    if (!data.mapped_count) {
      root.append(element('p','quiet','비교할 재료 정보가 없어요. 아래 준비할 재료를 확인해 주세요.'));
      return;
    }
    currentAvailability=data;
    for (const [label,names,empty,state] of [
      ['보유하고 있는 식재료',data.owned_ingredients,'보유한 재료가 없어요.','owned'],
      ['부족한 식재료',data.missing_ingredients,'부족한 재료가 없어요!',data.missing_ingredients.length?'missing':'owned']
    ]) {
      const row=element('p','ingredient-availability-row ingredient-availability-'+state);
      row.append(element('strong','',label),element('span','',names.length?names.join(', '):empty));
      root.append(row);
    }
  } catch(error) {
    root.replaceChildren(element('p','quiet',error.status===401?'로그인하면 보유 재료와 부족한 재료를 확인할 수 있어요.':'보유 재료를 확인하지 못했어요. 잠시 후 다시 시도해 주세요.'));
  }
}
async function actionFridge() {
  const session=await request('/api/home/session');
  if (!session?.user?.id) throw new Error('로그인 후 이용해 주세요.');
  const fridges=await request('/api/recipes/fridges');
  const selected=fridges.find(fridge=>fridge.selected);
  const expected=typeof fridgeId!=='undefined' && fridgeId || selected?.id;
  if (!selected || selected.id!==expected) throw new Error('선택한 냉장고가 변경됐어요. 현재 냉장고에서 레시피를 다시 열어 주세요.');
  actionUserId=session.user.id;
  return expected;
}
function openDialog(title,help,confirmText,rows,onConfirm,{cooking=false}={}) {
  const dialog=$('action-dialog'),close=$('action-close'),confirm=$('action-confirm');
  dialog.classList.toggle('cook-dialog',cooking);
  close.textContent=cooking?'닫기':'닫기 ×';
  if(cooking) confirm.before(close);
  else dialog.querySelector('.dialog-head').append(close);
  $('action-title').textContent=title;$('action-help').textContent=help;confirm.textContent=confirmText;
  $('action-error').hidden=true;$('action-list').replaceChildren(...rows);
  confirm.disabled=false;confirm.onclick=async()=>{
    confirm.disabled=true;$('action-error').hidden=true;
    try {await onConfirm();dialog.close();}
    catch(error) {$('action-error').hidden=false;$('action-error').textContent=error.message;confirm.disabled=false;}
  };
  dialog.showModal();
}
function checkRow(label,checked,extra) {
  const row=element('label','action-row'),box=element('input');box.type='checkbox';box.checked=checked;
  row.append(box,element('span','action-name',label));if(extra) row.append(extra);return {row,box};
}
const pendingCooks=new Map();
function cookAttemptKey(fid) {return 'aimeal-cook-pending:'+actionUserId+':'+fid+':'+(current.recipe_id||current.id);}
function pendingCook(fid) {
  const key=cookAttemptKey(fid);
  let value=pendingCooks.get(key);
  try {value=value || JSON.parse(sessionStorage.getItem(key));} catch {}
  return value && value.userId===actionUserId && typeof value.requestId==='string' && Array.isArray(value.used) && value.used.length &&
    value.used.every(row=>typeof row.name==='string' && typeof row.unit==='string' && Number.isFinite(row.amount) && row.amount>0) ? value : null;
}
async function submitCook(fid,attempt) {
  if (await actionFridge()!==fid) throw new Error('냉장고가 변경됐어요. 다시 확인해 주세요.');
  if (actionUserId!==attempt.userId) throw new Error('로그인 계정이 변경됐어요. 다시 확인해 주세요.');
  const key=cookAttemptKey(fid);
  pendingCooks.set(key,attempt);
  try {sessionStorage.setItem(key,JSON.stringify(attempt));} catch {}
  const params=new URLSearchParams({recipe_id:current.recipe_id||current.id,request_id:attempt.requestId});
  try {
    await request('/api/fridge/items/consume?'+params,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(attempt.used)});
  } catch(error) {
    // A definitive rejection did not change stock; let the user correct it.
    // Network/5xx outcomes remain pending and always reuse the original token.
    if ([400,401,403,404,422].includes(error.status) || error.status===409 && /수량이 부족/.test(error.message)) {
      pendingCooks.delete(key);try {sessionStorage.removeItem(key);} catch {}
    }
    throw error;
  }
  pendingCooks.delete(key);try {sessionStorage.removeItem(key);} catch {}
  $('cook-done').disabled=true;$('cook-done').querySelector('span').textContent='조리 완료됨';
  status(`맛있게 드세요! 냉장고에서 ${attempt.used.length}가지 재료를 뺐어요.`);
  await loadIngredientAvailability();
}
async function addToShopping() {
  if(!current) return;
  let fid;try{fid=await actionFridge();}catch(error){status(error.message);return;}
  const actor=actionUserId;
  let saved=null;try{saved=JSON.parse(sessionStorage.getItem('aimeal-recipe-missing:'+fid+':'+(current.recipe_id||current.id)));}catch{}
  if (currentAvailability?.fridge_id===fid && currentAvailability.recipe_id===(current.recipe_id||current.id)) saved=currentAvailability.missing_ingredients;
  const known=Array.isArray(saved) && saved.every(name=>typeof name==='string' && name.trim());
  if(known&&!saved.length) {status('부족한 재료가 없어요. 재료 종류 기준이며, 수량은 확인해 주세요.');return;}
  const names=known?saved:recipeNames(current.ingredients_raw);
  if(!names.length) {status('담을 재료를 찾지 못했어요. 장보기에서 직접 추가해 주세요.');return;}
  const rows=names.map(name=>({name,...checkRow(name,known)}));
  openDialog('장보기에 담을 재료',known?'부족한 재료예요. 현재 냉장고를 확인하고 담을 재료를 골라 주세요.':'레시피 재료예요. 장보기에 담을 재료를 골라 주세요.','장보기에 담기',rows.map(r=>r.row),async()=>{
    if (await actionFridge()!==fid) throw new Error('냉장고가 변경됐어요. 다시 확인해 주세요.');
    if (actionUserId!==actor) throw new Error('로그인 계정이 변경됐어요. 다시 확인해 주세요.');
    const picked=rows.filter(r=>r.box.checked).map(r=>r.name);
    if(!picked.length) throw new Error('담을 재료를 하나 이상 골라 주세요.');
    let added=0,already=0;
    for(const name of picked) {
      const result=await request('/api/shopping/items',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({name,planned_qty:1,source:'recipe',memo:`레시피 '${current.title}' 재료`.slice(0,100)})});
      result?.created===false?already++:added++;
    }
    status(`장보기에 ${added}개를 담았어요.`+(already?` (이미 있던 ${already}개 제외)`:''));
  });
}
async function cookDone() {
  if(!current) return;
  let items,fid;
  try {
    fid=await actionFridge();
    const pending=pendingCook(fid);
    if (pending) {
      openDialog('이전 조리 결과 확인','이전 요청의 완료 여부를 확인하지 못했어요. 같은 요청 번호와 사용량으로 확인하며, 이미 저장됐다면 다시 차감하지 않아요.','냉장고에서 빼기',
        pending.used.map(row=>element('p','action-row',`${row.name} ${row.amount}${row.unit}`)),()=>submitCook(fid,pending),{cooking:true});
      return;
    }
    items=await request('/api/fridge/items/cook-candidates?'+new URLSearchParams({recipe_id:current.recipe_id||current.id}));
  } catch(error) {status(error.message);return;}
  const actor=actionUserId;
  const groups=new Map();
  for(const item of items||[]) {
    const key=item.name+'\u0000'+item.unit,g=groups.get(key)||{name:item.name,unit:item.unit,amount:0};
    g.amount+=Number(item.amount)||0;groups.set(key,g);
  }
  const found=[...groups.values()].filter(g=>g.amount>0);
  if(!found.length) {status('이 레시피의 표준 재료 ID와 일치하는 사용 가능한 냉장고 재료가 없어요. 미인식·모호한 재료명과 소비기한을 확인해 주세요.');return;}
  const rows=found.map(g=>{
    const input=element('input','action-amount');input.type='number';input.min='0';input.step='any';input.max=String(g.amount);
    input.value=String(g.amount<1?g.amount:1);input.setAttribute('aria-label',`${g.name} 사용량 (${g.unit})`);
    const extra=element('span','action-qty');extra.append(input,element('span','',`${g.unit} / 남은 ${Math.round(g.amount*100)/100}${g.unit}`));
    return {g,input,...checkRow(g.name,true,extra)};
  });
  const cookRequestId=crypto.randomUUID();
  openDialog('조리 완료','사용한 재료와 양을 확인하면 냉장고에서 빼 드려요.','냉장고에서 빼기',rows.map(r=>r.row),async()=>{
    if (await actionFridge()!==fid) throw new Error('냉장고가 변경됐어요. 다시 확인해 주세요.');
    if (actionUserId!==actor) throw new Error('로그인 계정이 변경됐어요. 다시 확인해 주세요.');
    const used=rows.filter(r=>r.box.checked).map(r=>({name:r.g.name,unit:r.g.unit,amount:Number(r.input.value)}));
    if(!used.length) throw new Error('사용한 재료를 하나 이상 골라 주세요.');
    if(used.some(u=>!(u.amount>0))) throw new Error('사용량은 0보다 크게 입력해 주세요.');
    const pending=pendingCook(fid);
    if (pending && JSON.stringify(pending.used)!==JSON.stringify(used)) throw new Error('이전 조리 결과부터 확인해 주세요. 사용량을 바꿔 다시 실행하지 않았어요.');
    await submitCook(fid,pending || {requestId:cookRequestId,userId:actor,used});
  },{cooking:true});
}
$('add-shopping').addEventListener('click',addToShopping);
$('cook-done').addEventListener('click',cookDone);
$('action-close').addEventListener('click',()=>$('action-dialog').close());
