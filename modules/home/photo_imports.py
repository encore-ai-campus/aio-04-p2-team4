"""Photo review imports only; no fridge, shopping or budget UI is copied."""

from modules.home.integrations import write_inventory
import json
from shared.home_activity.common import require, number, text_field, transaction, encode, now, today
from modules.activity.repository import activity
from modules.home.integrations import ingredient

class PhotoImports:
    def import_ingredients(self):
            db,b=self.db,self.body
            items=b.get('items')
            require(isinstance(items,list) and 1<=len(items)<=100,'품목을 1~100개 입력해 주세요.')
            values=[]
            for item in items:
                require(isinstance(item,dict),'품목 내용을 확인해 주세요.')
                values.append(ingredient(item))
            require(b.get('expense',0)==0,'식재료 사진 등록은 가계부 금액을 기록하지 않습니다.')
            upload_id=text_field(b,'uploadId',32,False)
            key=self.headers.get('Idempotency-Key',''); require(8<=len(key)<=120,'중복 방지 키가 필요합니다.')
            signature=self.route+'|'+encode(b)
            with transaction(db):
                operation=db.execute('SELECT * FROM operations WHERE user_id=%s AND key=%s',(self.uid,key)).fetchone()
                if operation:
                    require(operation['signature']==signature,'다른 요청에 사용한 키입니다.',409)
                    return self.json(json.loads(operation['response']))
                if upload_id:
                    upload=db.execute('SELECT * FROM uploads WHERE id=%s AND user_id=%s',(upload_id,self.uid)).fetchone()
                    require(upload is not None,'촬영한 사진을 찾을 수 없습니다.',404)
                    require(not upload['imported'],'이미 등록에 사용한 사진입니다.',409)
                    db.execute('UPDATE uploads SET imported=1 WHERE id=%s',(upload_id,))
                for value in values:
                    write_inventory(db,'INSERT INTO inventory(fridge_id,name,amount,unit,category,expiry,created_at) VALUES(%s,%s,%s,%s,%s,%s,%s)',(self.fid,*value,now()),self.uid)
                activity(db,self.fid,self.uid,'register',f'사진으로 식재료 {len(values)}종을 등록했어요.',', '.join(v[0] for v in values),'식재료 사진 등록')
                result={'ok':True,'count':len(values)}
                db.execute('INSERT INTO operations VALUES(%s,%s,%s,%s)',(self.uid,key,signature,encode(result)))
            return self.json(result)

    def import_receipt(self):
            db,b=self.db,self.body
            items=b.get('items')
            require(isinstance(items,list) and 1<=len(items)<=100,'품목을 1~100개 입력해 주세요.')
            values=[]
            totals=[]
            for item in items:
                require(isinstance(item,dict),'품목 내용을 확인해 주세요.')
                values.append(ingredient(item))
                totals.append(None if item.get('total') is None else number(item,'total',0,100000000,integer=True))
            upload_id=text_field(b,'uploadId',32,False)
            amount=number(b,'expense',0,100000000,0,integer=True)
            key=self.headers.get('Idempotency-Key',''); require(8<=len(key)<=120,'중복 방지 키가 필요합니다.')
            signature=self.route+'|'+encode(b)
            with transaction(db):
                operation=db.execute('SELECT * FROM operations WHERE user_id=%s AND key=%s',(self.uid,key)).fetchone()
                if operation:
                    require(operation['signature']==signature,'다른 요청에 사용한 키입니다.',409)
                    return self.json(json.loads(operation['response']))
                if upload_id:
                    upload=db.execute('SELECT * FROM uploads WHERE id=%s AND user_id=%s',(upload_id,self.uid)).fetchone()
                    require(upload is not None,'업로드 이미지를 찾을 수 없습니다.',404)
                    require(not upload['imported'],'이미 냉장고에 등록한 영수증입니다.',409)
                    db.execute('UPDATE uploads SET imported=1 WHERE id=%s',(upload_id,))
                for value,total in zip(values,totals):
                    inventory_id=write_inventory(db,'INSERT INTO inventory(fridge_id,name,amount,unit,category,expiry,created_at) VALUES(%s,%s,%s,%s,%s,%s,%s)',(self.fid,*value,now()),self.uid).inserted_id
                    db.execute('INSERT INTO receipt_items(fridge_id,actor_id,upload_id,inventory_id,name,amount,unit,total,created_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)',
                        (self.fid,self.uid,upload_id or None,inventory_id,value[0],value[1],value[2],total,now()))
                activity(db,self.fid,self.uid,'register',f'영수증 식재료 {len(values)}종을 등록했어요.',', '.join(v[0] for v in values),'영수증 등록')
                if amount:
                    db.execute('INSERT INTO expenses(fridge_id,actor_id,title,amount,purchased_at,created_at) VALUES(%s,%s,%s,%s,%s,%s)',(self.fid,self.uid,'영수증 구매',amount,today().isoformat(),now()))
                result={'ok':True,'count':len(values)}
                db.execute('INSERT INTO operations VALUES(%s,%s,%s,%s)',(self.uid,key,signature,encode(result)))
            return self.json(result)

