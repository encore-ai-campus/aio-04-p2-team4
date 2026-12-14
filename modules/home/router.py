"""Home-owned endpoints. Other team routers are not modified."""
import re
from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import Response
from modules.home.transport import FeatureContext, SSEBridge
from modules.home.integrations import snapshot
from modules.home.notifications import received_invitations, mark_notifications_read
from modules.home.streaming import stop_chat_stream
from shared.home_activity.common import require, text_field
from shared.home_activity.dependencies import database, get_current_user, get_optional_user, get_db
from shared.account_session import verify_browser_origin
from shared.fridge_context import authorized_fridge, remember_fridge
from shared.login_scope import ensure_fridge

router=APIRouter(prefix='/api/home',tags=['home'])

@router.get('/status')
def module_status(): return {'module':'home','status':'implemented'}

@router.get('/session')
def session(user=Depends(get_optional_user)):
    if user is None: return {'user':None,'csrf':''}
    with database() as db:
        profile=db.execute('SELECT id,name FROM profiles WHERE id=%s',(user.id,)).fetchone()
        require(profile is not None,'팀 프로필 등록을 먼저 완료해 주세요.',409)
        return {'user':dict(profile),'csrf':''}

@router.get('/fridges')
def fridges(user=Depends(get_current_user),db=Depends(get_db)):
    rows = [dict(r) for r in db.execute('SELECT f.*,m.role FROM fridges f JOIN members m ON f.id=m.fridge_id WHERE m.user_id=%s',(user.id,))]
    if not rows:
        ensure_fridge(user.id)
        rows = [dict(r) for r in db.execute('SELECT f.*,m.role FROM fridges f JOIN members m ON f.id=m.fridge_id WHERE m.user_id=%s',(user.id,))]
    return {'items':rows}


@router.post('/active-fridge', dependencies=[Depends(verify_browser_origin)])
def select_fridge(request: Request, response: Response, body: dict = Body(...), user=Depends(get_current_user)):
    fid = authorized_fridge(user.id, body.get('fridge_id'))
    remember_fridge(request, response, fid)
    return {'fridge_id': fid}

@router.get('/invitations')
def invitations(user=Depends(get_current_user),db=Depends(get_db)):
    return {'items':received_invitations(db,user.id)}

@router.put('/me/shortcuts')
def shortcuts(request:Request,body:dict=Body(...),user=Depends(get_current_user),db=Depends(get_db)):
    return FeatureContext(request,db,user.id,body).save_shortcuts()

@router.get('/fridges/{fid}/state')
def state(fid:str,request:Request,user=Depends(get_current_user),db=Depends(get_db)):
    return snapshot(FeatureContext(request,db,user.id,fid=fid))

@router.post('/fridges/{fid}/notifications/read')
def read_notifications(fid:str,request:Request,body:dict=Body(...),user=Depends(get_current_user),db=Depends(get_db)):
    context=FeatureContext(request,db,user.id,body,fid)
    return mark_notifications_read(db,user.id,context.fid,body)

@router.get('/fridges/{fid}/conversations')
def list_conversations(fid:str,request:Request,user=Depends(get_current_user),db=Depends(get_db)):
    return FeatureContext(request,db,user.id,fid=fid).list_conversations()

@router.post('/fridges/{fid}/conversations')
def create_conversation(fid:str,request:Request,user=Depends(get_current_user),db=Depends(get_db)):
    return FeatureContext(request,db,user.id,fid=fid).create_conversation()

@router.delete('/fridges/{fid}/conversations/{cid}')
def delete_conversation(fid:str,cid:int,request:Request,body:dict=Body(default={}),user=Depends(get_current_user),db=Depends(get_db)):
    return FeatureContext(request,db,user.id,body,fid).delete_conversation(cid)

@router.get('/fridges/{fid}/chat')
def messages(fid:str,request:Request,user=Depends(get_current_user),db=Depends(get_db)):
    return FeatureContext(request,db,user.id,fid=fid).list_messages()

@router.post('/fridges/{fid}/chat')
def chat(fid:str,request:Request,body:dict=Body(...),user=Depends(get_current_user),db=Depends(get_db)):
    return FeatureContext(request,db,user.id,body,fid).chat()

@router.delete('/fridges/{fid}/chat')
def delete_messages(fid:str,request:Request,body:dict=Body(default={}),user=Depends(get_current_user),db=Depends(get_db)):
    return FeatureContext(request,db,user.id,body,fid).delete_messages()

@router.post('/fridges/{fid}/chat/stream')
def stream(fid:str,request:Request,body:dict=Body(...),user=Depends(get_current_user)):
    return SSEBridge(request,user.id,fid,body).response()

@router.post('/fridges/{fid}/chat/streams/{rid}/stop')
def stop(fid:str,rid:str,request:Request,body:dict=Body(default={}),user=Depends(get_current_user),db=Depends(get_db)):
    return stop_chat_stream(FeatureContext(request,db,user.id,body,fid),rid)

@router.post('/fridges/{fid}/conversations/{cid}/inventory-actions/restore')
def restore(fid:str,cid:int,request:Request,body:dict=Body(...),user=Depends(get_current_user),db=Depends(get_db)):
    return FeatureContext(request,db,user.id,body,fid).restore_chat_expiry_question(cid)

@router.post('/fridges/{fid}/conversations/{cid}/domain-actions/{aid}')
def choose_domain(fid:str,cid:int,aid:str,request:Request,body:dict=Body(...),user=Depends(get_current_user),db=Depends(get_db)):
    return FeatureContext(request,db,user.id,body,fid).choose_domain_action(cid,aid)

@router.post('/fridges/{fid}/conversations/{cid}/inventory-actions/{aid}')
def choose(fid:str,cid:int,aid:str,request:Request,body:dict=Body(...),user=Depends(get_current_user),db=Depends(get_db)):
    return FeatureContext(request,db,user.id,body,fid).choose_chat_inventory_expiry(cid,aid)

@router.post('/speech/transcribe')
def transcribe(body:dict=Body(...),user=Depends(get_current_user)):
    from modules.home.speech import transcribe_question
    return transcribe_question(body)

@router.post('/receipts/parse')
def parse_receipt(body:dict=Body(...),user=Depends(get_current_user)):
    from modules.home.ocr import receipt_lines_to_items
    return {'items':receipt_lines_to_items(text_field(body,'text',20000,False))}

@router.post('/uploads')
def upload(request:Request,body:dict=Body(...),user=Depends(get_current_user),db=Depends(get_db)):
    return FeatureContext(request,db,user.id,body).upload()

@router.api_route('/uploads/{upload_id}',methods=['GET'])
@router.api_route('/uploads/{upload_id}/{action}',methods=['POST'])
def analyze(upload_id:str,request:Request,action:str='',user=Depends(get_current_user),db=Depends(get_db)):
    require(re.fullmatch(r'[a-f0-9]{32}',upload_id) is not None,'이미지 ID를 확인해 주세요.')
    context=FeatureContext(request,db,user.id)
    row=db.execute('SELECT * FROM uploads WHERE id=%s AND user_id=%s',(upload_id,user.id)).fetchone()
    require(row is not None,'이미지를 찾을 수 없습니다.',404)
    require(re.fullmatch(r'[a-f0-9]{32}\.(png|jpeg|webp)',row['filename']) is not None,'이미지 경로를 확인해 주세요.')
    path=context.data_dir/'uploads'/row['filename']
    require(path.is_file(),'이미지 파일을 찾을 수 없습니다.',404)
    if not action: return Response(path.read_bytes(),media_type=row['mime'])
    if action=='analyze':
        from modules.home.photo_analysis import analyze_photo
        return analyze_photo(path)
    if action=='ingredients':
        from modules.home.vision import recognize_ingredients
        return recognize_ingredients(path)
    if action=='ocr':
        from modules.home.ocr import ocr_image,receipt_lines_to_items
        raw,language=ocr_image(path)
        return {'text':raw,'language':language,'engine':'easyocr','items':receipt_lines_to_items(raw)}
    require(False,'지원하지 않는 이미지 작업입니다.',404)

@router.post('/fridges/{fid}/ingredients/import')
def import_ingredients(fid:str,request:Request,body:dict=Body(...),user=Depends(get_current_user),db=Depends(get_db)):
    return FeatureContext(request,db,user.id,body,fid).import_ingredients()

@router.post('/fridges/{fid}/receipts/import')
def import_receipt(fid:str,request:Request,body:dict=Body(...),user=Depends(get_current_user),db=Depends(get_db)):
    return FeatureContext(request,db,user.id,body,fid).import_receipt()
