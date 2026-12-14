"""Install the feature UI without replacing the team's application or routes."""
from fastapi import APIRouter
from fastapi.responses import HTMLResponse,JSONResponse
from fastapi.staticfiles import StaticFiles
from shared.home_activity.common import Problem
from shared.home_activity.config import PROJECT_ROOT
from modules.home.templates import render_index

WEB_ROOT=PROJECT_ROOT/'web'
web_router=APIRouter(include_in_schema=False)

@web_router.get('/aimeal/')
def home_page():
    return HTMLResponse(render_index((WEB_ROOT/'index.html').read_text(encoding='utf-8'),WEB_ROOT),headers={'Cache-Control':'no-cache'})

def install_home_activity(app):
    async def problem_handler(request,error):
        return JSONResponse({'error':{'code':error.code,'message':error.message}},status_code=error.status)
    app.add_exception_handler(Problem,problem_handler)
    app.include_router(web_router)
    app.mount('/aimeal',StaticFiles(directory=WEB_ROOT),name='home-activity-assets')
