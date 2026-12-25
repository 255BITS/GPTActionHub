"""Passwords stored before the passlib and bcrypt upgrade must keep working.

Run with SERVICE=portal pytest -q tests.
"""
import importlib.util
import os
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

if os.environ.get('SERVICE', 'portal') != 'portal':
    pytest.skip('Only the portal stores passwords', allow_module_level=True)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Published crypt_blowfish test vector for a password longer than bcrypt's 72 bytes.
LONG_PASSWORD = '0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789chars after 72 are ignored'
LONG_PASSWORD_HASH = '$2b$05$abcdefghijklmnopqrstuu5s2v8.iXieOjg/.AySBTTZIIVFJeBui'


@pytest.fixture
def auth(monkeypatch):
    monkeypatch.delenv('MATTERMOST_WEBHOOK_URL', raising=False)
    monkeypatch.setitem(sys.modules, 'shared.couch', SimpleNamespace(db=Mock(), logs_db=Mock()))
    # Loaded on its own so that the app imported by the other tests keeps its own mocks.
    spec = importlib.util.spec_from_file_location('auth_service_under_test', ROOT / 'portal/app/services/auth_service.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_stored_hash_still_accepts_its_password(auth):
    user = {'password_hash': LONG_PASSWORD_HASH}
    auth.db.get_user_by_email.return_value = user
    assert auth.authenticate_user('user@example.invalid', LONG_PASSWORD) is user
    with pytest.raises(auth.InvalidPasswordError):
        auth.authenticate_user('user@example.invalid', 'wrong password')


@pytest.mark.parametrize('password', ['short password', LONG_PASSWORD, 'pässwörd' * 12])
def test_new_accounts_can_sign_in(auth, password):
    auth.db.get_user_by_email.return_value = None
    auth.db.save.side_effect = lambda document: document
    user = auth.create_user('user@example.invalid', password)
    auth.db.get_user_by_email.return_value = user
    assert auth.authenticate_user('user@example.invalid', password) is user
