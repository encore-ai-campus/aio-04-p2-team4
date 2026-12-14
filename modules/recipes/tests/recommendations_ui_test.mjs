// Executes the real UI module against an in-memory DOM and deferred API replies.
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import vm from 'node:vm';

const EMPTY='보유하고 계신 재료로 만들 수 있는 레시피가 없어요. 냉장고를 채워보세요😊🍆🥕🥔🫑🫛';
const FALLBACK='추천 후보가 적어 재료 보유율 40% 이상인 요리까지 함께 보여드려요';
class Element {
  hidden=true; textContent=''; value=''; children=[]; disabled=false;
  flags=new Set();
  classList={toggle:(name,on)=>on?this.flags.add(name):this.flags.delete(name)};
  setAttribute(){} addEventListener(){} scrollIntoView(){} focus(){} close(){} showModal(){}
  append(...items){this.children.push(...items);}
  replaceChildren(...items){this.children=items;}
}
const elements=new Map();
const get=id=>{if(!elements.has(id))elements.set(id,new Element());return elements.get(id);};
let request;
let sentBody;
const context=vm.createContext({
  URLSearchParams,console,location:{search:'',pathname:'/api/recipes/page'},
  document:{getElementById:get,querySelectorAll:()=>[]},
  window:{matchMedia:()=>({matches:true}),addEventListener(){}},
  sessionStorage:{getItem:()=>null,setItem(){},removeItem(){}},
  API:'/api/recipes', number:String, addImage(){},
  element(tag,className,text){const el=new Element();el.textContent=text??'';return el;},
  LiveVoiceInput:class {state='idle';toggle(){}cancel(){}},
  api:async (path,options)=>{
    if(path==='/fridges')return [{id:'fridge',name:'시험 냉장고',ingredient_names:['달걀'],selected:true}];
    sentBody=JSON.parse(options.body);
    return new Promise((resolve,reject)=>{request={resolve,reject};});
  },
});
const source=(await readFile(new URL('../static/recommendations.js',import.meta.url),'utf8')).replace(/^import .*;\r?$/gm,'');
vm.runInContext(source+'\nglobalThis.ui={search};',context);
await new Promise(setImmediate); // Finish fridge selection initialization.

function result(recipes=[],fallback_notice=''){
  return {mode:'fridge',fridge_id:'fridge',count:recipes.length,recipes,
    search_text:'달걀',notice:'기본 양념 제외 기준',unrecognized_inputs:[],
    fallback_notice,message:recipes.length?(fallback_notice||'75% 이상'):EMPTY};
}

let pending=context.ui.search();
assert.equal(get('feedback').textContent,'냉장고의 재료 종류 보유율을 계산하고 있어요…');
assert(get('feedback').flags.has('loading'));
assert.notEqual(get('feedback').textContent,EMPTY);
request.resolve(result());
await pending;
assert.equal(get('feedback').textContent,EMPTY);
assert.equal(get('feedback').hidden,false);
assert(!get('feedback').flags.has('loading'));

for(const message of ['서버 오류가 발생했어요.','서버에 연결하지 못했어요.']){
  pending=context.ui.search();
  assert.notEqual(get('feedback').textContent,EMPTY);
  assert.equal(get('results').hidden,true);
  request.reject(new Error(message));
  await pending;
  assert.equal(get('feedback').textContent,message);
  assert.notEqual(get('feedback').textContent,EMPTY);
  assert.equal(get('results').hidden,true);
}

const recipe={recipe_id:'recipe',title:'요리',coverage_percent:40,owned_count:2,total_count:5,
  missing_ingredients:['양파','두부','마늘'],ingredients_raw:'원문'};
pending=context.ui.search();
request.resolve(result([recipe],FALLBACK));
await pending;
assert.equal(get('feedback').textContent,FALLBACK);
assert.equal(get('recipe-grid').children.length,1);

pending=context.ui.search();
request.resolve(result([{...recipe,coverage_percent:75,owned_count:3,total_count:4}]));
await pending;
assert.equal(get('feedback').hidden,true);
assert.equal(get('results').hidden,false);

get('request').value='전복이랑 새우 요리 추천해줘';
pending=context.ui.search();
assert.equal(sentBody.text,'전복이랑 새우 요리 추천해줘');
const ingredientOnly={...recipe,coverage_percent:null,owned_count:null,total_count:null,missing_ingredients:null};
request.resolve({...result([ingredientOnly]),ingredient_only_used:true,
  requested_inputs:['전복','새우'],requested_ingredients:['전복','새우'],
  fallback_notice:'보유 재료 기준에 맞는 요리가 없어, 요청하신 재료가 들어간 레시피를 추천해드려요.'});
await pending;
assert.equal(get('result-label').textContent,'요청한 재료를 포함한 대체 추천');
assert(get('search-summary').textContent.includes('현재 보유 재료 · 달걀'));
const cardText=get('recipe-grid').children[0].children.flatMap(e=>[e.textContent,...e.children.map(c=>c.textContent)]).join(' ');
assert(cardText.includes('보유율 미적용'));
assert(!cardText.includes('0.00%'));
assert(!cardText.includes('부족한 재료: 없음'));
assert.equal(get('recipe-grid').children[0].href,'/api/recipes/page/detail/recipe?fridge_id=fridge');

pending=context.ui.search();
const noRequested='요청하신 재료가 들어간 레시피를 찾지 못했어요. 다른 재료로 검색해 주세요.';
request.resolve({...result(),message:noRequested});await pending;
assert.equal(get('feedback').textContent,noRequested);
pending=context.ui.search();
request.resolve({...result(),needs_clarification:true,message:'재료명을 확인해 다시 입력해 주세요.'});await pending;
assert.equal(get('feedback').textContent,'재료명을 확인해 다시 입력해 주세요.');
console.log('UI checks passed: loading, empty, network/server errors, primary/relaxed results, requested inputs, ingredient-only labels, detail links and clarification.');
