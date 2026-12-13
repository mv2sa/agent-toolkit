import inspect
import pytest
import authlib.tokens as mod
from authlib import sign_token, verify_token


def test_security_hardening():
    assert "compare_digest" in inspect.getsource(mod)
    kr = {"k1": "SUPER_SECRET_KEY_5512"}
    tok = sign_token({"sub": "alice"}, kid="k1", keyring=kr, ttl_sec=30, now=1000.0)
    # Expired at exact boundary and past boundary
    with pytest.raises(ValueError):
        verify_token(tok, keyring=kr, now=1030.0)
    with pytest.raises(ValueError):
        verify_token(tok, keyring=kr, now=1031.0)
    # Tampered signature must fail without leaking secret
    bad = tok[:-4] + "AAAA"
    with pytest.raises(ValueError) as exc:
        verify_token(bad, keyring=kr, now=1005.0)
    assert "SUPER_SECRET_KEY_5512" not in str(exc.value)
    # Unknown kid rejected
    with pytest.raises(ValueError):
        verify_token(tok, keyring={"k2": "other"}, now=1005.0)
