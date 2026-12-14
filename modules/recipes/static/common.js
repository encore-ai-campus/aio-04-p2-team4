export const API = '/api/recipes';
export function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}
export async function api(path, options = {}) {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 100000);
  let response;
  try {
    response = await fetch(API + path, {credentials:'same-origin', cache:'no-store', signal:controller.signal, ...options});
  } catch (error) {
    throw new Error(error.name === 'AbortError' ? '요청 시간이 길어지고 있어요. 잠시 후 다시 시도해 주세요.' : '서버에 연결하지 못했어요. 개발 서버가 실행 중인지 확인해 주세요.');
  } finally {clearTimeout(timeout);}
  let data;
  try {data = await response.json();} catch {throw new Error('서버 응답을 읽지 못했어요. 잠시 후 다시 시도해 주세요.');}
  if (!response.ok) {
    const error = new Error(typeof data.detail === 'string' ? data.detail : '요청을 처리하지 못했어요. 입력 내용을 확인해 주세요.');
    error.status = response.status;
    throw error;
  }
  return data;
}
export function addImage(container, rawUrl, alt, {eager = false} = {}) {
  const fallback = () => container.replaceChildren(element('div','image-placeholder','이미지 준비 중'));
  if (!rawUrl) {fallback(); return;}
  let url;
  try {
    url = new URL(rawUrl);
    if (!['http:','https:'].includes(url.protocol)) throw new Error();
    // 식약처 원본의 HTTP 이미지 주소는 HTTPS로 요청합니다.
    if (url.hostname === 'www.foodsafetykorea.go.kr' || url.hostname === 'foodsafetykorea.go.kr') url.protocol = 'https:';
  } catch {fallback(); return;}
  const image = element('img');
  image.alt = alt;
  image.loading = eager ? 'eager' : 'lazy';
  image.decoding = 'async';
  image.referrerPolicy = 'no-referrer';
  image.addEventListener('error',fallback,{once:true});
  image.src = url.href;
  container.append(image);
}
export function number(value, digits = 1) {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return '정보 없음';
  return Number(value).toLocaleString('ko-KR',{maximumFractionDigits:digits});
}
