"use strict";

let showActivityTimeline, showActivityEditor;
let activityFilter = '';
let activityItems = [];
let activityRequest = 0;

const activityPaths = {register:'M4 8V4h4m8 0h4v4M4 16v4h4m8 0h4v-4M8 12h8',cook:'M7 14C1 14 1 6 7 6c1-5 9-5 10 0 6 0 6 8 0 8M7 14v7h10v-7M7 17h10',shopping:'M3 9h18l-2 11H5L3 9ZM8 3 5 9m11-6 3 6M9 12v5m6-5v5',discard:'M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7'};
function activityIcon(type) {
  if (type === 'use') type = 'cook';
  return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="' + (activityPaths[type] || activityPaths.register) + '"/></svg>';
}
showActivityEditor = function() {
  const activityKey = crypto.randomUUID();
  const local = new Date(Date.now() - new Date().getTimezoneOffset()*60000).toISOString().slice(0,16);
  sharingDialog('활동 기록하기','<form class="panel-form" id="service-activity"><label>활동 종류<select name="type"><option value="register">재료 등록</option><option value="cook">조리 완료</option><option value="discard">재료 폐기</option></select></label>' + field('label','활동 내용','','required maxlength="80" placeholder="예: 양상추를 폐기했어요."') + field('detail','상세 내용','','maxlength="200"') + '<label id="discard-reason" hidden>폐기 사유<input name="reason" maxlength="120" placeholder="예: 변질"></label>' + field('timestamp','기록 시각',local,'type="datetime-local" required max="' + local + '"') + '<p class="detail">이 창은 활동 기록만 저장하며 냉장고 재고나 소비 통계를 변경하지 않아요.</p></form>','기록 저장',dialog => busy(dialog.querySelector('[data-sharing-confirm]'),async () => {
    const form = dialog.querySelector('form'); if (!form.reportValidity()) return;
    const b = Object.fromEntries(new FormData(form)); b.timestamp = new Date(b.timestamp).toISOString();
    await api(fpath('activities'),'POST',b,activityKey);
    closeSharingDialog(false); activityFilter = ''; activityMonth=activityDay(b.timestamp).slice(0,7); showActivityTimeline(); notify('활동 기록을 저장했어요.');
  }));
  const form = $('#service-activity');
  form.elements.type.addEventListener('change',() => {
    const discard = form.elements.type.value === 'discard';
    $('#discard-reason').hidden = !discard;
    form.elements.reason.required = discard;
  });
  form.addEventListener('submit',event => { event.preventDefault(); $('#sharing-dialog [data-sharing-confirm]').click(); });
};
