"""Authenticated desktop/mobile smoke on a disposable DB and local server.

Requires playwright and an installed Edge. Uses test-only FastAPI dependency
overrides inside this process; no bypass exists in the production application.
"""
import json
import os
import socket
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import sync_playwright,expect
from test_integration import PostgresTests
from app import app
from shared.home_activity.common import today

def main():
    PostgresTests.setUpClass()
    case=PostgresTests('test_session_fridges_and_cross_fridge_access')
    server=None; thread=None
    try:
        case.setUp()
        sock=socket.socket(); sock.bind(('127.0.0.1',0))
        port=sock.getsockname()[1]
        server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=port,log_level='error'))
        thread=threading.Thread(target=server.run,kwargs={'sockets':[sock]},daemon=True); thread.start()
        for _ in range(100):
            if server.started: break
            time.sleep(.1)
        out=Path(os.environ.get('AIMEAL_SCREENSHOTS','test-results/home_activity'))
        out.mkdir(parents=True,exist_ok=True)
        errors=[]
        with sync_playwright() as playwright:
            browser=playwright.chromium.launch(channel='msedge',headless=True)
            for width,height in ((1280,900),(390,844)):
                context=browser.new_context(viewport={'width':width,'height':height},locale='ko-KR',timezone_id='Asia/Seoul',reduced_motion='reduce')
                page=context.new_page()
                page.on('pageerror',lambda error:errors.append(str(error)))
                page.goto(f'http://127.0.0.1:{port}/aimeal/')
                page.wait_for_function('authenticatedUser && activeFridge && !document.body.classList.contains("booting")')
                expect(page.locator('#workspace-bar')).to_be_visible()
                page.screenshot(path=str(out/f'home-{width}.png'),full_page=True)
                page.locator('#question').click()
                expect(page.locator('#chat-page')).to_be_visible()
                page.locator('#question').fill('올리브유 한 병 냉장고에 추가해줘')
                page.locator('#question').press('Enter')
                choice=page.get_by_role('button',name='21일 후(냉장보관이면 보통 21일)',exact=True).last
                expect(choice).to_be_visible(timeout=15000)
                choice.click()
                page.wait_for_function('!chatPending && state.inventory.some(item => item.name === "올리브유")')
                page.screenshot(path=str(out/f'chat-{width}.png'),full_page=True)
                page.evaluate('navigate("timeline")')
                expect(page.locator('.activity-calendar-table')).to_be_visible()
                page.locator('[data-activity-day="'+today().isoformat()+'"]').click()
                expect(page.locator('dialog[open] .activity-day-records')).to_be_visible()
                page.screenshot(path=str(out/f'activity-{width}.png'),full_page=True)
                page.get_by_role('button',name='닫기',exact=True).click()
                overflow=page.evaluate('document.documentElement.scrollWidth > innerWidth+1')
                assert not overflow, f'Horizontal overflow at {width}'
                context.close()
            browser.close()
        assert not errors,errors
        print(json.dumps({'viewports':[1280,390],'flows':['home','chat-entry','stream','expiry-choice','registration','calendar','day-dialog'],'page_errors':errors},ensure_ascii=False))
    finally:
        if server: server.should_exit=True
        if thread: thread.join(timeout=5)
        case.tearDown()
        PostgresTests.tearDownClass()

if __name__=='__main__': main()
