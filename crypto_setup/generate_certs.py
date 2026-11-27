"""
Generates the SMILE PKI (BSI TR-02102 conformant, hybrid post-quantum).

* TLS / certificate keys: ECDSA brainpoolP384r1, certificates signed with SHA-384.
* Every identity (server, clients, code signing) additionally gets an ML-DSA-65
  signing key and a hybrid KEM key (ECDH brainpoolP384r1 + ML-KEM-1024) for
  model encryption; both public keys are embedded in the certificate together
  with an ML-DSA-87 signature of the CA (see shared/pqcrypto.py).
* Files per identity <name>: <name>.key (classic), <name>.pq.key (ML-DSA),
  <name>.kem.key (KEM), <name>.pem (certificate). The CA has ca.key, ca.pem, ca.pq.key, ca.pq.pub.
  Private key files are written with mode 0600.
"""
import datetime
import ipaddress
import os
import sys
from pathlib import Path

import yaml
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from shared import pqcrypto  # noqa: E402

CA_VALIDITY_DAYS = 5 * 365
LEAF_VALIDITY_DAYS = 365


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def generate_ca(certs_dir: Path):
    """Generates the self-signed Root CA (classic key + ML-DSA-87 key)."""
    print("-> Generating new Root CA...")
    key = pqcrypto.generate_classic_key()
    pqcrypto.save_classic_key(key, certs_dir / "ca.key")
    ca_pq = pqcrypto.generate_pq_keypair(pqcrypto.PQ_ALG_CA)
    pqcrypto.save_pq_key(ca_pq, certs_dir / pqcrypto.CA_PQ_KEY_FILE)
    pqcrypto.save_pq_public(ca_pq, certs_dir / pqcrypto.CA_PQ_PUB_FILE)

    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "SMILE Root CA")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(_now())
        .not_valid_after(_now() + datetime.timedelta(days=CA_VALIDITY_DAYS))
        # path_length=0: the CA issues end-entity certificates only.
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(digital_signature=False, content_commitment=False, key_encipherment=False,
                          data_encipherment=False, key_agreement=False, key_cert_sign=True,
                          crl_sign=True, encipher_only=False, decipher_only=False),
            critical=True,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(key, hashes.SHA384())
    )
    (certs_dir / "ca.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    print(f"\t- Root CA certificate saved to {certs_dir / 'ca.pem'}")
    return key, cert, ca_pq


def load_ca(certs_dir: Path):
    print("-> Found existing Root CA. Loading it.")
    key = pqcrypto.load_classic_key(certs_dir / "ca.key")
    cert = x509.load_pem_x509_certificate((certs_dir / "ca.pem").read_bytes())
    ca_pq = pqcrypto.load_pq_key(certs_dir / pqcrypto.CA_PQ_KEY_FILE)
    return key, cert, ca_pq


def generate_cert(
    subject_name: str,
    roles: list,
    ca_key,
    ca_cert,
    ca_pq,
    certs_dir: Path,
    is_server: bool = False,
    is_code_signing: bool = False,
):
    """Generates a server, client or code signing certificate, signed by the CA."""
    key = pqcrypto.generate_classic_key()
    pqcrypto.save_classic_key(key, certs_dir / f"{subject_name}.key")

    subject_attributes = [x509.NameAttribute(NameOID.COMMON_NAME, subject_name)]
    for role in roles:
        subject_attributes.append(x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, role))
    subject = x509.Name(subject_attributes)

    not_after = _now() + datetime.timedelta(days=LEAF_VALIDITY_DAYS)
    builder = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(_now())
        .not_valid_after(not_after)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=False,
                          data_encipherment=False, key_agreement=False, key_cert_sign=False,
                          crl_sign=False, encipher_only=False, decipher_only=False),
            critical=True,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_cert.public_key()), critical=False
        )
    )

    if is_server:
        # IP address or DNS name for the SAN.
        try:
            san_entry = x509.IPAddress(ipaddress.ip_address(subject_name))
        except ValueError:
            san_entry = x509.DNSName(subject_name)
        builder = builder.add_extension(x509.SubjectAlternativeName([san_entry]), critical=False)
        eku = ExtendedKeyUsageOID.SERVER_AUTH
    else:
        eku = ExtendedKeyUsageOID.CODE_SIGNING if is_code_signing else ExtendedKeyUsageOID.CLIENT_AUTH
    builder = builder.add_extension(x509.ExtendedKeyUsage([eku]), critical=False)

    # Hybrid identity: ML-DSA-65 signing key and ML-KEM/ECDH encryption key, bound to this
    # certificate by the CA's ML-DSA-87 signature.
    pq = pqcrypto.generate_pq_keypair(pqcrypto.PQ_ALG_LEAF)
    pqcrypto.save_pq_key(pq, certs_dir / f"{subject_name}.pq.key")
    kem = pqcrypto.generate_kem_keypair()
    pqcrypto.save_kem_key(kem, certs_dir / f"{subject_name}.kem.key")
    ext = pqcrypto.make_pq_extension(ca_pq, subject, key.public_key(), pq, kem.public, not_after)
    builder = builder.add_extension(ext, critical=False)

    cert = builder.sign(ca_key, hashes.SHA384())
    (certs_dir / f"{subject_name}.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    print(f"\t- Certificate and keys for '{subject_name}' saved to {certs_dir}")


def main():
    """Generates all certificates based on config.yaml."""
    print("Starting certificate generation process...")

    base_dir = Path(__file__).parent
    certs_dir = base_dir / "certs"
    os.makedirs(certs_dir, exist_ok=True)

    with open(base_dir / "config.yaml", "r") as f:
        config = yaml.safe_load(f)

    if all((certs_dir / n).exists() for n in ("ca.key", "ca.pem", pqcrypto.CA_PQ_KEY_FILE, pqcrypto.CA_PQ_PUB_FILE)):
        ca_key, ca_cert, ca_pq = load_ca(certs_dir)
    else:
        ca_key, ca_cert, ca_pq = generate_ca(certs_dir)

    print("\n-> Generating Server Certificate...")
    generate_cert(config["server"]["common_name"], [], ca_key, ca_cert, ca_pq, certs_dir, is_server=True)

    print("\n-> Generating Code Signing Certificate...")
    generate_cert(pqcrypto.CODE_SIGNING_IDENTITY, [], ca_key, ca_cert, ca_pq, certs_dir, is_code_signing=True)

    print("\n-> Generating Client Certificates...")
    for client in config.get("clients", []):
        generate_cert(client["name"], client["roles"], ca_key, ca_cert, ca_pq, certs_dir)

    print("\nCertificate generation complete.")


if __name__ == "__main__":
    main()
