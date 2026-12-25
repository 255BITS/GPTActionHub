"""The proxy must keep the query string that a host configured on its API URL.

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
        seen.append(dict(request.url.params))
        return httpx.Response(200, text='ok')

    offline_client = functools.partial(httpx.AsyncClient, transport=httpx.MockTransport(upstream))
    monkeypatch.setattr(module.httpx, 'AsyncClient', offline_client)
    monkeypatch.setattr(module, 'async_log', AsyncMock())
    monkeypatch.setattr(module, 'validate_auth', lambda token, auth: True)
    path = {'path_id': 'p', 'operation_id': 'op', 'method': 'GET', 'url': 'https://api.example.invalid/search?key=fixed', 'params': []}
    monkeypatch.setitem(module.action_lookup_table, 'action', {'api_links': [{'api_id': 'api', 'paths': [path]}], 'auths': [{}]})
    monkeypatch.setitem(module.url_api_lookup_table, 'api', {'paths': [path]})

    async def call(url):
        response = await module.app.test_client().get(url, headers={'Authorization': 'Basic dTpw'})
        assert response.status_code == 200

    asyncio.run(call('/action/op'))
    asyncio.run(call('/action/op?q=cats'))
    assert seen == [{'key': 'fixed'}, {'key': 'fixed', 'q': 'cats'}]
