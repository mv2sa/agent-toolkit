from authlib import sign_token, verify_token


def test_sign_and_verify_with_key_rotation():
    kr = {"k1": "secret-one-xyz", "k2": "secret-two-abc"}
    tok = sign_token({"sub": "alice"}, kid="k1", keyring=kr, ttl_sec=60, now=1000.0)
    claims = verify_token(tok, keyring=kr, now=1010.0)
    assert claims["sub"] == "alice"
    tok2 = sign_token({"sub": "bob"}, kid="k2", keyring=kr, ttl_sec=60, now=1000.0)
    assert verify_token(tok2, keyring=kr, now=1010.0)["sub"] == "bob"
