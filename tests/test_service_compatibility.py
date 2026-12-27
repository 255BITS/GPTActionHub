"""Exercise installed service entry points without DB, account or API access.

Run separately for each service with SERVICE=<directory> pytest -q tests.
"""
import asyncio
import base64
import importlib
import json
import os
from pathlib import Path
import socket
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
SERVICE = os.environ.get('SERVICE', 'portal')
sys.path[:0] = [str(ROOT / SERVICE), str(ROOT)]

@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError('Unmocked network access in offline service test')
    monkeypatch.setattr(socket.socket, 'connect', forbidden)
    monkeypatch.delenv('MATTERMOST_WEBHOOK_URL', raising=False)
    monkeypatch.setenv('AWS_EC2_METADATA_DISABLED', 'true')


def test_real_service_routes(monkeypatch):
    if SERVICE == 'portal':
        db = Mock()
        db.count_apis.return_value = 0
        monkeypatch.setitem(sys.modules, 'shared.couch', SimpleNamespace(db=db, logs_db=Mock()))
        monkeypatch.setenv('FLASK_SECRET', 'offline-test-secret')
        monkeypatch.setenv('GITHUB_CLIENT_ID', 'offline-client')
        module = importlib.import_module('main')
        assert module.app.secret_key == 'offline-test-secret'
        client = module.app.test_client()
        assert client.get('/login').status_code == 200
        from app.services import auth_service
        stored = {'_id': 'fixture-user', 'password_hash': auth_service.bcrypt.hash('fixture-password')}
        db.get_user_by_email.return_value = stored
        assert auth_service.authenticate_user('fixture@example.invalid', 'fixture-password') == stored
        with pytest.raises(auth_service.InvalidPasswordError):
            auth_service.authenticate_user('fixture@example.invalid', 'wrong')
        assert client.get('/').status_code == 200
        response = client.get('/login/github')
        assert response.status_code == 302
        assert response.location.startswith('https://github.com/login/oauth/authorize?')
        with client.session_transaction() as session:
            session['user_id'] = 'test-user'
        assert client.post('/logout').status_code == 200
        with client.session_transaction() as session:
            assert 'user_id' not in session
        check_action_exports(client, db, monkeypatch)
        # Run the existing OpenAPI fixture regressions against this real import.
        existing = importlib.import_module('portal.tests.unit.test_swagger_service')
        for name in dir(existing):
            if name.startswith('test_'):
                getattr(existing, name)()
    elif SERVICE == 'memory':
        module = importlib.import_module('app')
        monkeypatch.setattr(module.memorydb, 'write', Mock())
        monkeypatch.setattr(module.memorydb, 'read', Mock(return_value={'message': 'saved'}))
        client = module.app.test_client()
        assert client.get('/').status_code == 200
        assert client.post('/conversation/write', json={'message': 'hello'}).status_code == 204
        assert client.get('/conversation/read').json == {'message': 'saved'}
        assert client.get('/invalid/read').status_code == 400
    elif SERVICE == 'stability':
        module = importlib.import_module('stability')
        monkeypatch.setattr(module.requests, 'post', Mock(return_value=SimpleNamespace(status_code=200, json=lambda: {'artifacts': [{'base64': 'aW1hZ2U='}]})))
        monkeypatch.setattr(module, 'upload_to_s3', Mock(return_value='fixture.png'))
        monkeypatch.setattr(module, 'get_s3', Mock(return_value=SimpleNamespace(generate_presigned_url=Mock(return_value='https://example.invalid/image'))))
        client = module.app.test_client()
        assert client.get('/').status_code == 200
        response = client.post('/text-to-image', headers={'STABILITY_API_KEY': 'offline-key'}, json={'text': 'fixture'})
        assert response.status_code == 200
        assert 'https://example.invalid/image' in response.text
        assert module.requests.post.call_args.kwargs['json']['width'] == 640
    else:
        asyncio.run(check_async_service(monkeypatch))


def check_action_exports(client, db, monkeypatch):
    from couchdb.client import Document
    from cryptography.fernet import Fernet
    from app.services.credentials_service import CredentialsService

    monkeypatch.setenv('ENCRYPTION_KEY', Fernet.generate_key().decode())
    record = {
        'auth_type': 'api_key_basic', 'username': 'fixture-user',
        'password': CredentialsService().encrypt('fixture-password'),
    }
    db.get_auths_for_actions.return_value = [record]
    api = {'description': 'Fixture', 'title': 'Fixture', 'privacy_policy': 'Sample', 'paths': []}
    link = {'api_id': 'api', 'paths': []}
    for method in ['GET', 'POST']:
        path = {'path_id': method, 'method': method, 'operation_id': method.lower(), 'params': []}
        api['paths'].append(path)
        link['paths'].append(path)
    action = {'_id': 'fixture', 'name': 'Example', 'user_id': 'owner', 'api_links': [link]}

    def get_document(key):
        if key == 'fixture':
            return action
        if key == ['api']:
            return [api]
        return Document({'_id': key, 'email': 'fixture@example.invalid'})

    db.get.side_effect = get_document
    assert client.get('/openapi/fixture.json').status_code == 200
    assert client.get('/privacy_policy/fixture').status_code == 200
    export = client.get('/fixie_ai/fixture.tsx')
    assert export.status_code == 200
    assert 'process.env.GPTACTIONHUB_ACTION_CREDENTIAL' in export.text
    assert export.text.count('Authorization: `Basic ${basicAuth}`') == 2
    with client.session_transaction() as session:
        session['user_id'] = 'other-user'
    assert client.get('/actions/fixture').status_code == 302
    db.get_auths_for_actions.assert_not_called()

    with client.session_transaction() as session:
        session['user_id'] = 'owner'
    page = client.get('/actions/fixture')
    assert page.status_code == 200
    assert 'fixture-user:fixture-password' in page.text
    db.get_auths_for_actions.assert_called_once_with('fixture')


async def check_async_service(monkeypatch):
    if SERVICE == 'together':
        import together
        model = {'name': 'offline-model', 'display_name': 'Fixture', 'display_type': 'language', 'description': 'fixture', 'config': {'prompt_format': '{prompt}', 'stop': ['END']}}
        monkeypatch.setattr(together.Models, 'list', Mock(return_value=[model]))
        monkeypatch.setattr(together.Complete, 'create', Mock(return_value={'output': {'choices': [{'text': 'done'}]}}))
        module = importlib.import_module('together_app')
    else:
        module = importlib.import_module(SERVICE)
    client = module.app.test_client()
    assert (await client.get('/')).status_code == 200
    if SERVICE == 'persona':
        monkeypatch.setattr(module, 'post_persona', AsyncMock(return_value={'id': 'fixture'}))
        monkeypatch.setattr(module, 'get_persona_status', AsyncMock(return_value={'status': 'completed', 'image_url': 'https://example.invalid/persona'}))
        response = await client.post('/profile', json={'prompt': 'fixture', 'happy': '0.5'})
        assert await response.get_data(as_text=True) == 'https://example.invalid/persona'
        module.post_persona.assert_awaited_once_with('fixture', 'dev', 0.5, 0.0)
    elif SERVICE == 'zazzle':
        entry = SimpleNamespace(title='Gift', media_content=[{'url': 'https://example.invalid/image'}], description='<p>Safe text</p>', id='https://example.invalid/gift', price='$1')
        monkeypatch.setattr(module.feedparser, 'parse', Mock(return_value=SimpleNamespace(entries=[entry])))
        response = await client.get('/search?q=fixture')
        assert response.status_code == 200
        assert 'Gift, Safe text' in await response.get_data(as_text=True)
    elif SERVICE == 'together':
        assert (await client.get('/model_list')).status_code == 200
        response = await client.post('/completion', json={'prompt': 'hello', 'model_name': 'offline-model'})
        assert response.status_code == 200
        assert 'Response: done' in await response.get_data(as_text=True)
        together.Complete.create.assert_called_once_with(prompt='hello', model='offline-model', max_tokens=256, stop=['END'])
    elif SERVICE == 'proxy':
        response = await client.post('/missing/operation', json={})
        assert 'Action not found' in await response.get_data(as_text=True)
        await check_proxy_authentication(module, client, monkeypatch)


async def check_proxy_authentication(module, client, monkeypatch):
    from passlib.hash import bcrypt

    def encode(value):
        return base64.b64encode(value.encode()).decode()

    auth = {
        'auth_type': 'api_key_basic',
        'username': 'CaseSensitive',
        'password_hash': bcrypt.hash('PaSsWord'),
    }
    credential = {'name': 'X-Api-Key', 'value': 'private-upstream-secret'}
    path = {'operation_id': 'operation', 'path_id': 'path', 'params': [credential]}
    action = {'auths': [auth], 'api_links': [{'api_id': 'api', 'paths': [path]}]}
    target_path = {
        'path_id': 'path',
        'url': 'https://example.invalid/upstream',
        'method': 'POST',
        'params': [{'name': 'X-Api-Key', 'type': 'credential'}],
    }
    monkeypatch.setitem(module.action_lookup_table, 'action', action)
    monkeypatch.setitem(module.url_api_lookup_table, 'api', {'paths': [target_path]})

    upstream = module.httpx.Response(
        200, text='upstream result private-upstream-secret',
        headers={'X-Echo': 'private-upstream-secret', 'Set-Cookie': 'session=private-cookie'},
    )
    handler = Mock(return_value=upstream)
    transport = module.httpx.MockTransport(handler)
    client_class = module.httpx.AsyncClient
    monkeypatch.setattr(module.httpx, 'AsyncClient', lambda **kw: client_class(transport=transport, **kw))
    monkeypatch.setattr(module, 'async_log', AsyncMock())

    token = encode('CaseSensitive:PaSsWord')
    for header in [
        None, 'Bearer ' + token, 'Basic invalid!!', 'Basic ' + encode('CaseSensitive:wrong'),
        'Basic ' + encode('casesensitive:PaSsWord'), 'Basic ' + encode('CaseSensitive:' + 'x' * 73),
    ]:
        headers = {'Authorization': header} if header else {}
        response = await client.post('/action/operation', headers=headers, json={})
        assert response.status_code == 401
        assert response.headers['WWW-Authenticate'].startswith('Basic ')
        assert 'Missing or invalid Authorization' in await response.get_data(as_text=True)
    assert not module.validate_auth(token, {**auth, 'auth_type': 'unknown'})
    assert not module.validate_auth(token, {'auth_type': 'api_key_basic', 'username': 'CaseSensitive'})
    handler.assert_not_called()
    module.async_log.assert_not_called()

    request_headers = {'authorization': 'bAsIc ' + token, 'Proxy-Authorization': 'private-proxy'}
    response = await client.post(
        '/action/operation?echo=private-upstream-secret', headers=request_headers,
        json={'echo': 'private-upstream-secret', 'password': 'PaSsWord'},
    )
    assert response.status_code == 200
    assert 'upstream result private-upstream-secret' in await response.get_data(as_text=True)
    await asyncio.gather(*module.logging_tasks)
    handler.assert_called_once()
    forwarded = handler.call_args.args[0]
    assert forwarded.headers['X-Api-Key'] == 'private-upstream-secret'
    assert 'Authorization' not in forwarded.headers
    assert 'Proxy-Authorization' not in forwarded.headers
    logged_request, logged_response = module.async_log.call_args.args[:2]
    assert logged_request['headers']['X-Api-Key'] == '[REDACTED]'
    assert logged_response['headers']['set-cookie'] == '[REDACTED]'
    assert logged_response['content'] == 'upstream result [REDACTED]'

    # The upstream may require its own Authorization header, even on a failed call.
    credential['name'] = target_path['params'][0]['name'] = 'bearer'
    handler.side_effect = module.httpx.ReadTimeout('fixture timeout')
    response = await client.post('/action/operation', headers=request_headers, json={'password': 'PaSsWord'})
    assert response.status_code == 502
    assert await response.get_json() == {'error': 'Upstream request failed'}
    assert handler.call_args.args[0].headers['Authorization'] == 'Bearer private-upstream-secret'
    await asyncio.gather(*module.logging_tasks)
    assert module.async_log.await_count == 2
    assert module.async_log.call_args.args[-1] == 502
    assert module.async_log.call_args.args[0]['headers']['Authorization'] == '[REDACTED]'
    for call in module.async_log.await_args_list:
        logged = json.dumps(call.args[:2])
        for private in ('private-upstream-secret', token, 'PaSsWord', 'private-cookie', 'private-proxy'):
            assert private not in logged


def test_portal_requires_private_secret(monkeypatch):
    if SERVICE != 'portal':
        pytest.skip('portal only')
    monkeypatch.setitem(sys.modules, 'shared.couch', SimpleNamespace(db=Mock(), logs_db=Mock()))
    module = importlib.import_module('app')
    for bad_secret in [None, '', '  ', 'development', ' Development ']:
        if bad_secret is None:
            monkeypatch.delenv('FLASK_SECRET', raising=False)
        else:
            monkeypatch.setenv('FLASK_SECRET', bad_secret)
        with pytest.raises(RuntimeError, match='FLASK_SECRET'):
            module.create_app()


def test_proxy_redaction_encoded_forms(monkeypatch):
    if SERVICE != 'proxy':
        pytest.skip('proxy only')
    from urllib.parse import quote_plus
    module = importlib.import_module('proxy')
    secret = 'private+/secret"value'
    payload = {'body': json.dumps({'password': secret}), 'query': 'token=' + quote_plus(secret), 'response': [secret]}
    redacted = module.redact_log_value(payload, [secret])
    assert secret not in json.dumps(redacted)
    assert quote_plus(secret) not in redacted['query']
    assert json.loads(redacted['body']) == {'password': '[REDACTED]'}
    assert redacted['response'] == ['[REDACTED]']
