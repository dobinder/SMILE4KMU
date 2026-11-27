import json
import pickle
import sys
from pathlib import Path

import pytest
from sklearn.linear_model import LogisticRegression

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "crypto_setup"))

import generate_certs  # noqa: E402
from shared.model_protector.hybrid_kem_protector import HybridKemProtector  # noqa: E402


@pytest.fixture(scope="module")
def pki(tmp_path_factory):
    d = tmp_path_factory.mktemp("pki")
    ca_key, ca_cert, ca_pq = generate_certs.generate_ca(d)
    for name in ("smile-server", "trainer", "inference", "other_client"):
        generate_certs.generate_cert(name, [], ca_key, ca_cert, ca_pq, d, is_server=(name == "smile-server"))
    return d


@pytest.fixture(autouse=True)
def recipients(monkeypatch):
    monkeypatch.setenv("SMILE_MODEL_RECIPIENTS", "smile-server,inference")


def protector_for(pki, identity):
    p = HybridKemProtector()
    p.start()
    p.bind_identity(pki, identity)
    return p


@pytest.fixture(scope="module")
def model():
    return LogisticRegression().fit([[0], [1]], [0, 1])


def test_recipients_can_decrypt_and_run(pki, model):
    protected = protector_for(pki, "trainer").protect_model(pickle.dumps(model))
    for identity in ("inference", "smile-server"):
        assert protector_for(pki, identity).run_secure(protected, "predict", [[1]]).tolist() == [1]


def test_server_check_callback_sees_plaintext(pki, model):
    raw = pickle.dumps(model)
    protected = protector_for(pki, "trainer").protect_model(raw)
    seen = {}
    ok, _ = protector_for(pki, "smile-server").run_secure_model_check(protected, lambda b: (seen.setdefault("b", b) == raw, ""))
    assert ok


def test_stored_bytes_contain_no_plaintext_and_only_two_recipients(pki, model):
    raw = pickle.dumps(model)
    protected = protector_for(pki, "trainer").protect_model(raw)
    assert raw[:64] not in protected
    env = json.loads(protected)
    assert sorted(env["recipients"]) == ["inference", "smile-server"]


def test_non_recipient_cannot_decrypt(pki, model):
    protected = protector_for(pki, "trainer").protect_model(pickle.dumps(model))
    with pytest.raises(PermissionError):
        protector_for(pki, "other_client").run_secure(protected, "predict", [[1]])
    # the trainer itself is no recipient either
    with pytest.raises(PermissionError):
        protector_for(pki, "trainer").run_secure(protected, "predict", [[1]])


def test_swapping_recipient_entry_fails(pki, model):
    """The key wrap is bound to the recipient name: re-labelling another entry does not work."""
    protected = protector_for(pki, "trainer").protect_model(pickle.dumps(model))
    env = json.loads(protected)
    env["recipients"]["inference"] = env["recipients"]["smile-server"]
    with pytest.raises(RuntimeError):
        protector_for(pki, "inference").run_secure(json.dumps(env).encode(), "predict", [[1]])


def test_tampered_ciphertext_is_rejected(pki, model):
    protected = bytearray(protector_for(pki, "trainer").protect_model(pickle.dumps(model)))
    env = json.loads(protected)
    ct = bytearray(__import__("base64").b64decode(env["ct"]))
    ct[0] ^= 1
    env["ct"] = __import__("base64").b64encode(bytes(ct)).decode()
    with pytest.raises(RuntimeError):
        protector_for(pki, "inference").run_secure(json.dumps(env).encode(), "predict", [[1]])


def test_each_model_gets_a_fresh_key(pki, model):
    p = protector_for(pki, "trainer")
    a, b = p.protect_model(b"same"), p.protect_model(b"same")
    assert json.loads(a)["ct"] != json.loads(b)["ct"]


def test_recipient_with_foreign_ca_certificate_is_rejected(pki, tmp_path, monkeypatch):
    other = tmp_path / "other"
    other.mkdir()
    k, c, q = generate_certs.generate_ca(other)
    generate_certs.generate_cert("inference", [], k, c, q, other)
    # certificates of the foreign PKI do not verify against our CA
    (pki / "inference_backup.pem").write_bytes((other / "inference.pem").read_bytes())
    monkeypatch.setenv("SMILE_MODEL_RECIPIENTS", "inference_backup")
    from shared.pqcrypto import CertificateTrustError
    with pytest.raises(CertificateTrustError):
        protector_for(pki, "trainer").protect_model(b"x")


def test_missing_configuration_is_reported(pki, monkeypatch):
    monkeypatch.delenv("SMILE_MODEL_RECIPIENTS")
    with pytest.raises(RuntimeError, match="SMILE_MODEL_RECIPIENTS"):
        protector_for(pki, "trainer").protect_model(b"x")
    monkeypatch.setenv("SMILE_MODEL_RECIPIENTS", "inference")
    with pytest.raises(RuntimeError, match="not bound"):
        HybridKemProtector().protect_model(b"x")
