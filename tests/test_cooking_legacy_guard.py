"""Execute the legacy JS handlers without a browser or network."""
from pathlib import Path
import shutil
import subprocess

import pytest


def test_legacy_recipe_cannot_bypass_uuid_membership_path():
    node=shutil.which('node')
    if not node:pytest.skip('Node required')
    script=r'''
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const rid='11111111-1111-4111-8111-111111111111',key='22222222-2222-4222-8222-222222222222';
const source=fs.readFileSync('modules/fridge/app.js','utf8');
const text=source.slice(source.indexOf('async function completeCooking('),source.indexOf('form.addEventListener('));
const message={textContent:''},calls=[];
const context=vm.createContext({panelBody:{querySelector:()=>message},crypto:{randomUUID:()=>key},
  fridgeRoute:{consumeIngredients:async(...args)=>calls.push(args)},addActivity(){},saveState(){}});
vm.runInContext(text,context);
(async()=>{
  const button={disabled:false,dataset:{}};
  await context.completeCooking({id:'tomato-eggs',name:'예시',ingredients:[]},button);
  assert.equal(calls.length,0);assert(message.textContent.includes('표준 재료 ID'));
  await context.completeCooking({id:rid,name:'실제 레시피',ingredients:[]},button);
  assert.equal(calls.length,1);assert.equal(calls[0][1],rid);assert.equal(calls[0][2],key);
  const requests=[];
  const route=vm.createContext({URLSearchParams,state:{inventory:[]},document:{addEventListener(){}},
    fetch:async(url,options)=>{requests.push([url,options]);return{ok:true,status:200,json:async()=>[]};}});
  vm.runInContext(fs.readFileSync('modules/fridge/routes/fridge.js','utf8')+';globalThis.route=fridgeRoute;',route);
  await assert.rejects(()=>route.route.consumeIngredients([]));assert.equal(requests.length,0);
  await route.route.consumeIngredients([],rid,key);
  assert.equal(requests.length,1);
  const query=new URL(requests[0][0],'http://localhost').searchParams;
  assert.equal(query.get('recipe_id'),rid);assert.equal(query.get('request_id'),key);
})().catch(error=>{console.error(error);process.exitCode=1;});
'''
    result=subprocess.run([node,'-e',script],cwd=Path(__file__).resolve().parents[1],capture_output=True,text=True,timeout=15)
    assert result.returncode==0,result.stderr
