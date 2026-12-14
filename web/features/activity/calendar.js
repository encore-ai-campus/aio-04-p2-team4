"use strict";

const activityKinds={register:'재료 등록',use:'사용 완료',cook:'조리 완료',discard:'폐기'};
let activityMonth=todayInput().slice(0,7);
let activityCalendarScope=null;
let activityDeletePending=false;

function activityDay(timestamp) {
  return new Date(timestamp).toLocaleDateString('sv-SE',{timeZone:'Asia/Seoul'});
}

function activityDateLabel(day) {
  return new Intl.DateTimeFormat('ko-KR',{month:'long',day:'numeric',weekday:'long',timeZone:'Asia/Seoul'}).format(new Date(day+'T12:00:00+09:00'));
}

showActivityTimeline=function() {
  const scope=authenticatedUser?.id+':'+activeFridge;
  if (scope!==activityCalendarScope) { activityMonth=todayInput().slice(0,7); activityFilter=''; activityCalendarScope=scope; }
  const options=Object.entries(activityKinds).map(([type,label]) =>
    '<option value="'+type+'"'+(activityFilter===type?' selected':'')+'>'+label+'</option>').join('');
  const legend=Object.entries(activityKinds).map(([type,label]) =>
    '<span class="activity-legend-item activity-color-'+type+'">'+label+'</span>').join('');
  showPanel('활동 기록', `
    <div class="revision-page activity-calendar-page">
      <p class="detail activity-calendar-note">날짜를 눌러 재료 등록·사용 완료·조리 완료·폐기 기록을 확인하세요.</p>
      <div class="activity-calendar-toolbar">
        <button class="activity-record-button" id="write-activity" type="button">${icon(choices.timeline[1])}활동 기록하기</button>
        <div class="activity-month-controls">
          <button type="button" class="button-text" id="activity-prev" aria-label="이전 달">‹</button>
          <h2 id="activity-month" aria-live="polite"></h2>
          <button type="button" class="button-text" id="activity-next" aria-label="다음 달">›</button>
        </div>
        <div class="activity-calendar-filter">
          <label for="activity-type">활동 종류</label>
          <select id="activity-type"><option value="">전체</option>${options}</select>
        </div>
      </div>
      <div class="activity-legend">${legend}</div>
      <p id="activity-calendar-status" class="detail" role="status"></p>
      <div id="activity-content" aria-busy="true"></div>
    </div>`);
  $('#write-activity').addEventListener('click',showActivityEditor);
  $('#activity-prev').addEventListener('click',()=>moveActivityMonth(-1));
  $('#activity-next').addEventListener('click',()=>moveActivityMonth(1));
  $('#activity-type').addEventListener('change',event=>{ activityFilter=event.target.value; renderActivityCalendar(); });
  $('#activity-content').addEventListener('click',event=>{
    const button=event.target.closest('[data-activity-day]');
    if (button) showActivityDay(button.dataset.activityDay,button);
  });
  loadActivities();
};

function moveActivityMonth(offset) {
  const [year,month]=activityMonth.split('-').map(Number);
  const date=new Date(year,month-1+offset,1);
  if (date.getFullYear()<2000 || date.getFullYear()>9998) return;
  activityMonth=date.getFullYear()+'-'+String(date.getMonth()+1).padStart(2,'0'); loadActivities();
}

async function loadActivities() {
  const request=++activityRequest,month=activityMonth,fridge=activeFridge,user=authenticatedUser?.id,root=$('#activity-content');
  const current=()=>request===activityRequest && month===activityMonth && fridge===activeFridge && user===authenticatedUser?.id && root?.isConnected;
  const [year,number]=month.split('-').map(Number);
  $('#activity-month').textContent=year+'년 '+number+'월';
  $('#activity-prev').disabled=month==='2000-01'; $('#activity-next').disabled=month==='9998-12';
  root.setAttribute('aria-busy','true'); root.replaceChildren();
  $('#activity-calendar-status').textContent='이번 달 기록을 불러오고 있어요…';
  try {
    const items=[],seen=new Set(); let cursor=null;
    do {
      const qs=new URLSearchParams({month,limit:'100'}); if (cursor) qs.set('cursor',cursor);
      const result=await api('/api/fridges/'+fridge+'/activities?'+qs);
      if (!current()) return;
      items.push(...result.items.filter(item=>Object.hasOwn(activityKinds,item.type)));
      cursor=result.nextCursor;
      if (cursor && seen.has(cursor)) throw new Error('기록을 모두 불러오지 못했어요. 다시 시도해 주세요.');
      if (cursor) seen.add(cursor);
    } while (cursor);
    activityItems=items; root.setAttribute('aria-busy','false'); renderActivityCalendar();
  } catch(error) {
    if (!current()) return;
    activityItems=[]; root.setAttribute('aria-busy','false');
    $('#activity-calendar-status').textContent='기록을 불러오지 못했어요. '+error.message+' 페이지를 새로고침해 다시 시도해 주세요.';
  }
}

function visibleActivities() { return activityItems.filter(item=>!activityFilter || item.type===activityFilter); }

function renderActivityCalendar() {
  const root=$('#activity-content'); if (!root || root.getAttribute('aria-busy')==='true') return;
  const items=visibleActivities(),groups=new Map();
  for (const item of items) { const day=activityDay(item.timestamp); if (!groups.has(day)) groups.set(day,[]); groups.get(day).push(item); }
  const [year,month]=activityMonth.split('-').map(Number),start=new Date(year,month-1,1).getDay(),days=new Date(year,month,0).getDate();
  const cells=Math.ceil((start+days)/7)*7; let rows='';
  for (let index=0;index<cells;index++) {
    if (index%7===0) rows+='<tr>';
    const dayNumber=index-start+1;
    if (dayNumber<1 || dayNumber>days) rows+='<td class="activity-calendar-outside" aria-hidden="true"></td>';
    else {
      const day=activityMonth+'-'+String(dayNumber).padStart(2,'0'),entries=groups.get(day)||[],today=day===todayInput();
      const description=activityDateLabel(day)+(entries.length?', 활동 '+entries.length+'건':', 활동 없음');
      const chips=entries.slice(0,3).map(item=>'<span class="activity-calendar-event activity-color-'+item.type+'" title="'+escapeText(item.label)+'"><span class="calendar-event-title">'+escapeText(item.label)+'</span><span class="calendar-event-short">'+{register:'등록',use:'사용',cook:'조리',discard:'폐기'}[item.type]+'</span></span>').join('');
      rows+='<td><button type="button" class="activity-calendar-day" data-activity-day="'+day+'" aria-label="'+description+'"'+(today?' aria-current="date"':'')+'><span class="calendar-day-number">'+dayNumber+'</span><span class="calendar-events">'+chips+(entries.length>3?'<span class="calendar-more">+'+(entries.length-3)+'건</span>':'')+'</span></button></td>';
    }
    if (index%7===6) rows+='</tr>';
  }
  root.innerHTML='<table class="activity-calendar-table"><caption class="sr-only">'+year+'년 '+month+'월 활동 기록. 날짜를 선택하면 상세 기록이 열립니다.</caption><thead><tr>'+['일','월','화','수','목','금','토'].map(day=>'<th scope="col">'+day+'</th>').join('')+'</tr></thead><tbody>'+rows+'</tbody></table>';
  $('#activity-calendar-status').textContent=items.length?'이번 달 '+items.length+'건 · 날짜를 누르면 전체 기록을 볼 수 있어요.':'이번 달에는 '+(activityFilter?activityKinds[activityFilter]+' ':'')+'기록이 없어요.';
}

function showActivityDay(day,trigger) {
  const items=visibleActivities().filter(item=>activityDay(item.timestamp)===day);
  const content='<p class="detail">'+items.length+'건의 활동'+(activityFilter?' · '+activityKinds[activityFilter]:'')+'</p>'+(items.length?'<ol class="activity-timeline activity-day-records">'+items.map(item=>'<li class="activity-item activity-'+item.type+'" data-activity-record="'+item.id+'"><span class="activity-symbol">'+activityIcon(item.type)+'</span><div><div class="activity-record-heading"><span class="activity-tag activity-color-'+item.type+'">'+activityKinds[item.type]+'</span><button type="button" class="button-text" data-delete-activity="'+item.id+'" data-activity-created="'+escapeText(item.created_at)+'" aria-label="'+escapeText(item.label)+' 기록 삭제"'+(activityDeletePending?' disabled':'')+'>삭제</button></div><h3>'+escapeText(item.label)+'</h3>'+(item.detail?'<p>'+escapeText(item.detail)+'</p>':'')+'<p class="activity-meta"><time datetime="'+escapeText(item.timestamp)+'">'+new Intl.DateTimeFormat('ko-KR',{hour:'2-digit',minute:'2-digit',hour12:false,timeZone:'Asia/Seoul'}).format(new Date(item.timestamp))+'</time> · '+escapeText(item.actor)+' · '+escapeText(item.source)+'</p><div class="activity-delete-slot"></div></div></li>').join('')+'</ol>':'<p class="activity-empty-day">이 날짜에는 기록이 없어요.</p>');
  sharingDialog(activityDateLabel(day)+' 활동 기록',content,'닫기',()=>closeSharingDialog(),trigger);
  const dialog=$('#sharing-dialog'); dialog.classList.add('activity-day-dialog'); dialog.querySelector('[data-sharing-confirm]').hidden=true;
  const heading=dialog.querySelector('h2'),header=document.createElement('div'); header.className='activity-day-heading';
  heading.before(header); header.append(heading,dialog.querySelector('[data-sharing-cancel]')); dialog.querySelector('.sharing-actions').remove();
  heading.tabIndex=-1; heading.focus({preventScroll:true}); dialog.scrollTop=0;
  dialog.dataset.activityDay=day;
  dialog.addEventListener('click',event=>{
    const button=event.target.closest('[data-delete-activity]');
    if (!button || activityDeletePending) return;
    const record=button.closest('[data-activity-record]'),slot=record.querySelector('.activity-delete-slot');
    slot.innerHTML='<div class="activity-delete-confirm"><p>이 활동 기록을 삭제할까요? 재고·사용량·지출은 유지돼요.</p><div><button class="button-text" type="button" data-activity-delete-confirm>기록 삭제</button><button class="button-text" type="button" data-activity-delete-cancel>취소</button></div><p class="status" role="status"></p></div>';
    slot.querySelector('[data-activity-delete-cancel]').addEventListener('click',()=>{slot.replaceChildren();button.focus();});
    slot.querySelector('[data-activity-delete-confirm]').addEventListener('click',()=>deleteActivityRecord(Number(button.dataset.deleteActivity),button.dataset.activityCreated,day,dialog,slot));
    slot.querySelector('[data-activity-delete-cancel]').focus();
  });
}

async function deleteActivityRecord(id,createdAt,day,dialog,slot) {
  if (activityDeletePending) return;
  const user=authenticatedUser?.id,fridge=activeFridge,month=activityMonth;
  const view=$('#activity-content'),request=activityRequest;
  const current=()=>authenticatedUser?.id===user && activeFridge===fridge;
  activityDeletePending=true;
  for (const button of dialog.querySelectorAll('[data-delete-activity],.activity-delete-slot button')) button.disabled=true;
  slot.querySelector('.status').textContent='기록을 삭제하고 있어요…';
  try {
    await api('/api/fridges/'+fridge+'/activities/'+id,'DELETE',{createdAt});
    if (!current()) return;
    activityItems=activityItems.filter(item=>item.id!==id);
    state.timeline=(state.timeline || []).filter(item=>item.id!==id);
    if ($('#activity-content') && activityMonth===month) {
      if (view!==$('#activity-content') || request!==activityRequest) await loadActivities();
      else { ++activityRequest; $('#activity-content').setAttribute('aria-busy','false'); renderActivityCalendar(); }
      if (!current()) return;
      const trigger=document.querySelector('[data-activity-day="'+day+'"]');
      if (dialog.isConnected) {
        const scroll=dialog.scrollTop;
        showActivityDay(day,trigger); $('#sharing-dialog').scrollTop=scroll;
      } else if (trigger) sharingDialogReturnFocus=trigger;
    }
    notify('활동 기록을 삭제했어요.');
  } catch(error) {
    if (current() && slot.isConnected) slot.querySelector('.status').textContent='삭제 결과를 확인하지 못했어요. '+error.message+' 새로고침으로 기록을 확인해 주세요.';
  } finally {
    activityDeletePending=false;
    for (const button of document.querySelectorAll('.activity-day-dialog [data-delete-activity],.activity-day-dialog .activity-delete-slot button')) button.disabled=false;
  }
}
