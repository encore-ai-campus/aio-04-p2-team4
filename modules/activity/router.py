"""Activity endpoints; auth and fridge membership precede every operation."""
from fastapi import APIRouter, Body, Depends, Request
from modules.home.transport import FeatureContext
from shared.home_activity.dependencies import get_current_user,get_db

router=APIRouter(prefix='/api/activity',tags=['activity'])

@router.get('/status')
def module_status(): return {'module':'activity','status':'implemented'}

@router.get('/fridges/{fid}/activities')
def activities(fid:str,request:Request,user=Depends(get_current_user),db=Depends(get_db)):
    return FeatureContext(request,db,user.id,fid=fid).activities()

@router.post('/fridges/{fid}/activities')
def create_activity(fid:str,request:Request,body:dict=Body(...),user=Depends(get_current_user),db=Depends(get_db)):
    return FeatureContext(request,db,user.id,body,fid).create_activity()

@router.delete('/fridges/{fid}/activities/{aid}')
def delete_activity(fid:str,aid:int,request:Request,body:dict=Body(...),user=Depends(get_current_user),db=Depends(get_db)):
    return FeatureContext(request,db,user.id,body,fid).delete_activity(aid)
