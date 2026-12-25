"""The proxy must keep the query string that a host configured on its API URL, encoded as before.

Run with SERVICE=proxy pytest -q tests.
"""
import asyncio
import functools
import importlib
import os
from pathlib import Path
import sys
from unittest.mock import AsyncMock

import pytest

if os.environ.get('SERVICE') != 'proxy':
    pytest.skip('Only the proxy forwards requests', allow_module_level=True)

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'proxy'), str(ROOT)]


def test_configured_query_string_reaches_the_upstream_api(monkeypatch):
    module = importlib.import_module('proxy')
    seen = []

    def upstream(request):
        seen.append(request.url.raw_path.decode())
        return httpx.Response(200, text='ok')

    offline_client = functools.partial(httpx.AsyncClient, transport=httpx.MockTransport(upstream))
    monkeypatch.setattr(module.httpx, 'AsyncClient', offline_client)
    monkeypatch.setattr(module, 'async_log', AsyncMock())
    monkeypatch.setattr(module, 'validate_auth', lambda token, auth: True)
    paths = [
        {'path_id': 'p1', 'operation_id': 'search', 'method': 'GET', 'url': 'https://api.example.invalid/search?key=fixed', 'params': []},
        {'path_id': 'p2', 'operation_id': 'plain', 'method': 'GET', 'url': 'https://api.example.invalid/plain', 'params': []},
    ]
    monkeypatch.setitem(module.action_lookup_table, 'action', {'api_links': [{'api_id': 'api', 'paths': paths}], 'auths': [{}]})
    monkeypatch.setitem(module.url_api_lookup_table, 'api', {'paths': paths})

    async def call(url):
        response = await module.app.test_client().get(url, headers={'Authorization': 'Basic dTpw'})
        assert response.status_code == 200

    asyncio.run(call('/action/search'))
    asyncio.run(call('/action/search?q=two%20cats%2Bdogs'))
    asyncio.run(call('/action/plain'))
    assert seen == ['/search?key=fixed', '/search?key=fixed&q=two%20cats%2Bdogs', '/plain']
