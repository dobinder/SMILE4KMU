import base64
import json
import sys
from pathlib import Path

import pytest
from cryptography import x509

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "crypto_setup"))

from shared import pqcrypto  # noqa: E402
import generate_certs  # noqa: E402


@pytest.fixture(scope="module")
def pki(tmp_path_factory):
    """A throw-away PKI generated with the real generate_certs code."""
    d = tmp_path_factory.mktemp("pki")
    ca_key, ca_cert, ca_pq = generate_certs.generate_ca(d)
    generate_certs.generate_cert("alice", ["write_data"], ca_key, ca_cert, ca_pq, d)
    generate_certs.generate_cert("bob", ["read_data"], ca_key, ca_cert, ca_pq, d)
    generate_certs.generate_cert(pqcrypto.CODE_SIGNING_IDENTITY, [], ca_key, ca_cert, ca_pq, d, is_code_signing=True)
    generate_certs.generate_cert("server", [], ca_key, ca_cert, ca_pq, d, is_server=True)
    return {
        "dir": d, "ca_cert": ca_cert, "ca_pq": pqcrypto.load_ca_pq_public_for(d / "ca.pem"),
        "ca_key": ca_key, "ca_pq_secret": ca_pq,
    }


def _keys(pki, name):
    cert = x509.load_pem_x509_certificate((pki["dir"] / f"{name}.pem").read_bytes())
    return pqcrypto.peer_keys_from_certificate(cert, pki["ca_cert"], pki["ca_pq"])


def _obj(**kw):
    return {"purpose": "data", "dataset": "ds", "data": {"a": 1}, **kw}


def test_roundtrip(pki):
    signer = pqcrypto.load_signer(pki["dir"] / "alice.key")
    sig = pqcrypto.sign_object(signer, _obj())
    assert pqcrypto.verify_object(_obj(), sig, _keys(pki, "alice"))


def test_envelope_contains_both_algorithms(pki):
    signer = pqcrypto.load_signer(pki["dir"] / "alice.key")
    env = json.loads(base64.b64decode(pqcrypto.sign_object(signer, _obj())))
    assert env["v"] == 2
    assert env["alg"] == [pqcrypto.CLASSIC_ALG, pqcrypto.PQ_ALG_LEAF]
    assert len(env["sig"]) == 2


def test_tampered_data_rejected(pki):
    signer = pqcrypto.load_signer(pki["dir"] / "alice.key")
    sig = pqcrypto.sign_object(signer, _obj())
    assert not pqcrypto.verify_object(_obj(data={"a": 2}), sig, _keys(pki, "alice"))


def test_bound_to_dataset_and_purpose(pki):
    signer = pqcrypto.load_signer(pki["dir"] / "alice.key")
    sig = pqcrypto.sign_object(signer, _obj())
    assert not pqcrypto.verify_object(_obj(dataset="other"), sig, _keys(pki, "alice"))
    assert not pqcrypto.verify_object(_obj(purpose="model"), sig, _keys(pki, "alice"))


def test_other_signer_rejected(pki):
    signer = pqcrypto.load_signer(pki["dir"] / "alice.key")
    sig = pqcrypto.sign_object(signer, _obj())
    assert not pqcrypto.verify_object(_obj(), sig, _keys(pki, "bob"))


def test_both_signatures_are_required(pki):
    """Replacing either half with a signature from another identity must fail."""
    alice = pqcrypto.load_signer(pki["dir"] / "alice.key")
    bob = pqcrypto.load_signer(pki["dir"] / "bob.key")
    a = json.loads(base64.b64decode(pqcrypto.sign_object(alice, _obj())))
    b = json.loads(base64.b64decode(pqcrypto.sign_object(bob, _obj())))

    def pack(sigs):
        env = {**a, "sig": sigs}
        return base64.b64encode(pqcrypto.canonical_json(env)).decode()

    keys = _keys(pki, "alice")
    assert pqcrypto.verify_object(_obj(), pack(a["sig"]), keys)
    assert not pqcrypto.verify_object(_obj(), pack([b["sig"][0], a["sig"][1]]), keys)  # classic forged
    assert not pqcrypto.verify_object(_obj(), pack([a["sig"][0], b["sig"][1]]), keys)  # PQ forged


@pytest.mark.parametrize("mutate", [
    lambda e: {**e, "v": 1},
    lambda e: {**e, "alg": ["rsa-pss-sha256", "ML-DSA-65"]},
    lambda e: {**e, "alg": [pqcrypto.CLASSIC_ALG]},
    lambda e: {**e, "sig": e["sig"][:1]},
])
def test_envelope_downgrade_rejected(pki, mutate):
    signer = pqcrypto.load_signer(pki["dir"] / "alice.key")
    env = json.loads(base64.b64decode(pqcrypto.sign_object(signer, _obj())))
    forged = base64.b64encode(pqcrypto.canonical_json(mutate(env))).decode()
    assert not pqcrypto.verify_object(_obj(), forged, _keys(pki, "alice"))


@pytest.mark.parametrize("garbage", ["", "not-base64!!", base64.b64encode(b"{}").decode(), base64.b64encode(b"[1]").decode()])
def test_garbage_signature_rejected(pki, garbage):
    assert not pqcrypto.verify_object(_obj(), garbage, _keys(pki, "alice"))


def test_missing_purpose_rejected(pki):
    signer = pqcrypto.load_signer(pki["dir"] / "alice.key")
    sig = pqcrypto.sign_object(signer, _obj())
    assert not pqcrypto.verify_object({"data": {"a": 1}}, sig, _keys(pki, "alice"))


def test_cert_with_foreign_ca_rejected(pki, tmp_path):
    other_key, other_cert, other_pq = generate_certs.generate_ca(tmp_path)
    generate_certs.generate_cert("mallory", [], other_key, other_cert, other_pq, tmp_path)
    cert = x509.load_pem_x509_certificate((tmp_path / "mallory.pem").read_bytes())
    with pytest.raises(pqcrypto.CertificateTrustError):
        pqcrypto.peer_keys_from_certificate(cert, pki["ca_cert"], pki["ca_pq"])


def test_cert_with_classic_ca_but_forged_pq_binding_rejected(pki, tmp_path):
    """
    An attacker who can forge the *classical* CA signature (e.g. with a quantum
    computer) still cannot swap in his own ML-DSA key: the binding signature of
    the ML-DSA-87 CA key would not verify.
    """
    mallory_pq = pqcrypto.generate_pq_keypair(pqcrypto.PQ_ALG_LEAF)
    fake_ca_pq = pqcrypto.generate_pq_keypair(pqcrypto.PQ_ALG_CA)   # attacker does not own the real one
    key = pqcrypto.generate_classic_key()
    import datetime
    from cryptography.hazmat.primitives import hashes
    from cryptography.x509.oid import NameOID
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "mallory")])
    not_after = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=30)
    ext = pqcrypto.make_pq_extension(fake_ca_pq, subject, key.public_key(), mallory_pq, pqcrypto.generate_kem_keypair().public, not_after)
    cert = (
        x509.CertificateBuilder().subject_name(subject).issuer_name(pki["ca_cert"].subject)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(datetime.datetime.now(datetime.timezone.utc)).not_valid_after(not_after)
        .add_extension(ext, critical=False)
        .sign(pki["ca_key"], hashes.SHA384())          # genuine classical CA signature
    )
    with pytest.raises(pqcrypto.CertificateTrustError):
        pqcrypto.peer_keys_from_certificate(cert, pki["ca_cert"], pki["ca_pq"])


def test_cert_without_pq_extension_rejected(pki):
    import datetime
    from cryptography.hazmat.primitives import hashes
    from cryptography.x509.oid import NameOID
    key = pqcrypto.generate_classic_key()
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "plain")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder().subject_name(subject).issuer_name(pki["ca_cert"].subject)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now).not_valid_after(now + datetime.timedelta(days=30))
        .sign(pki["ca_key"], hashes.SHA384())          # valid classical CA signature, no PQ part
    )
    assert not pqcrypto.has_pq_extension(cert)
    with pytest.raises(pqcrypto.CertificateTrustError):
        pqcrypto.peer_keys_from_certificate(cert, pki["ca_cert"], pki["ca_pq"])


def test_kem_keys_are_authenticated_by_the_certificate(pki):
    keys = _keys(pki, "alice")
    assert keys.kem is not None and keys.kem.mlkem_alg == pqcrypto.KEM_MLKEM_ALG


def test_hybrid_kem_roundtrip_and_binding(pki):
    kem_key = pqcrypto.load_kem_key(pki["dir"] / "alice.kem.key")
    kek, eph, ct = pqcrypto.kem_encapsulate(_keys(pki, "alice").kem, b"ctx")
    assert pqcrypto.kem_decapsulate(kem_key, eph, ct, b"ctx") == kek
    assert pqcrypto.kem_decapsulate(kem_key, eph, ct, b"other") != kek          # bound to context
    other = pqcrypto.load_kem_key(pki["dir"] / "bob.kem.key")
    assert pqcrypto.kem_decapsulate(other, eph, ct, b"ctx") != kek              # only the recipient


def test_only_code_signing_cert_may_sign_modules(pki):
    code = x509.load_pem_x509_certificate((pki["dir"] / "code_signing.pem").read_bytes())
    client = x509.load_pem_x509_certificate((pki["dir"] / "alice.pem").read_bytes())
    pqcrypto.require_code_signing(code)
    with pytest.raises(pqcrypto.CertificateTrustError):
        pqcrypto.require_code_signing(client)


def test_module_signature(pki):
    signer = pqcrypto.load_signer(pki["dir"] / "code_signing.key")
    keys = _keys(pki, "code_signing")
    obj = pqcrypto.module_signing_object("check.py", b"print('hi')")
    sig = pqcrypto.sign_object(signer, obj)
    assert pqcrypto.verify_object(obj, sig, keys)
    assert not pqcrypto.verify_object(pqcrypto.module_signing_object("check.py", b"print('evil')"), sig, keys)
    assert not pqcrypto.verify_object(pqcrypto.module_signing_object("other.py", b"print('hi')"), sig, keys)


def test_private_keys_are_not_world_readable(pki):
    for name in ("alice.key", "alice.pq.key", "alice.kem.key", "ca.key", "ca.pq.key"):
        assert (pki["dir"] / name).stat().st_mode & 0o077 == 0


def test_only_brainpool_p384_accepted(tmp_path):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    path = tmp_path / "p256.key"
    path.write_bytes(ec.generate_private_key(ec.SECP256R1()).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    with pytest.raises(ValueError):
        pqcrypto.load_classic_key(path)
