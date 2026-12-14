"""Deleted browser sessions become guest/login responses, never fake outages."""
import io
import json
from urllib.error import HTTPError, URLError
from unittest.mock import patch

import pytest
from fastapi import HTTPException, Request, Response
from fastapi.testclient import TestClient

from app import app
from shared.fridge_context import ACTIVE_FRIDGE_COOKIE
from shared.supabase_account import (ACCESS_COOKIE, REFRESH_COOKIE, SupabaseConfig, SupabaseUser,
                                     SessionExpired, authenticated_user, call)

CONFIG = SupabaseConfig('https://example.supabase.co', 'test-public-key')


@pytest.fixture(autouse=True)
def auth_config(monkeypatch):
    monkeypatch.setenv('SUPABASE_URL',CONFIG.url)
    monkeypatch.setenv('SUPABASE_PUBLISHABLE_KEY',CONFIG.public_key)


@pytest.mark.parametrize('code',['refresh_token_not_found','refresh_token_already_used','session_not_found','user_not_found'])
def test_invalid_session_codes_are_unauthorized_not_unavailable(code):
    error=HTTPError(CONFIG.url,400,'invalid session',{},io.BytesIO(json.dumps({'error_code':code}).encode()))
    with patch('shared.supabase_account.urlopen',side_effect=error),pytest.raises(HTTPException) as result:
        call(CONFIG,'/auth/v1/token?grant_type=refresh_token',method='POST',body={'refresh_token':'fake-deleted-token'})
    assert result.value.status_code==401


@pytest.mark.parametrize('error',[URLError('network unavailable'),HTTPError(CONFIG.url,503,'unavailable',{},io.BytesIO(b'{}'))])
def test_real_connection_failures_stay_unavailable(error):
    with patch('shared.supabase_account.urlopen',side_effect=error),pytest.raises(HTTPException) as result:
        call(CONFIG,'/auth/v1/token?grant_type=refresh_token',method='POST',body={'refresh_token':'fake-token'})
    assert result.value.status_code==503


def expired_client():
    client=TestClient(app)
    for name,value in [(ACCESS_COOKIE,'fake-expired-access'),(REFRESH_COOKIE,'fake-deleted-refresh'),(ACTIVE_FRIDGE_COOKIE,'fake-fridge')]:
        client.cookies.set(name,value,domain='testserver.local',path='/')
    return client


def test_home_with_deleted_credentials_returns_guest_and_clears_cookies():
    with expired_client() as client,patch('shared.supabase_account.get_user',side_effect=HTTPException(401,'invalid access')),patch('shared.supabase_account.call',side_effect=HTTPException(401,'invalid refresh')):
        response=client.get('/api/home/session')
        assert response.status_code==200
        assert response.json()['user'] is None
        assert all(name not in client.cookies for name in (ACCESS_COOKIE,REFRESH_COOKIE,ACTIVE_FRIDGE_COOKIE))
        assert client.get('/api/home/session').json()['user'] is None


def test_profile_with_deleted_credentials_returns_login_error_and_clears_cookies():
    with expired_client() as client,patch('shared.supabase_account.get_user',side_effect=HTTPException(401,'invalid access')),patch('shared.supabase_account.call',side_effect=HTTPException(401,'invalid refresh')):
        response=client.get('/api/profile/me')
    assert response.status_code==401
    assert all(name not in client.cookies for name in (ACCESS_COOKIE,REFRESH_COOKIE,ACTIVE_FRIDGE_COOKIE))


def test_home_does_not_clear_login_on_real_outage():
    with expired_client() as client,patch('shared.supabase_account.get_user',side_effect=HTTPException(401,'invalid access')),patch('shared.supabase_account.call',side_effect=HTTPException(503,'upstream unavailable')):
        response=client.get('/api/home/session')
    assert response.status_code==503
    assert ACCESS_COOKIE in client.cookies and REFRESH_COOKIE in client.cookies
    assert not response.headers.get_list('set-cookie')


def test_successful_refresh_still_sets_new_session():
    request=Request({'type':'http','method':'GET','path':'/','headers':[(b'cookie',f'{ACCESS_COOKIE}=old; {REFRESH_COOKIE}=refresh'.encode())]})
    response=Response()
    user=SupabaseUser('00000000-0000-0000-0000-000000000001','test@example.com','new-access',CONFIG)
    session={'access_token':'new-access','refresh_token':'new-refresh','expires_in':3600}
    with patch('shared.supabase_account.get_user',side_effect=[HTTPException(401,'expired'),user]),patch('shared.supabase_account.call',return_value=session):
        assert authenticated_user(request,response,CONFIG)==user
    cookies=response.headers.getlist('set-cookie')
    assert any('new-access' in header for header in cookies)
    assert any('new-refresh' in header for header in cookies)


def test_invalid_refresh_logout_clears_local_credentials():
    error=HTTPError(CONFIG.url,400,'invalid session',{},io.BytesIO(b'{"error_code":"refresh_token_not_found"}'))
    with TestClient(app) as client,patch('shared.supabase_account.urlopen',side_effect=error):
        client.cookies.set(REFRESH_COOKIE,'fake-deleted-refresh',domain='testserver.local',path='/')
        response=client.post('/api/auth/logout')
    assert response.status_code==204
    assert REFRESH_COOKIE not in client.cookies
