"""PoliteClient's per-host TLS exceptions (config/tls/hosts.toml): legacy renegotiation for a few servers, an expected
certificate name for a site served under its hosting platform's certificate. Certificate verification is never turned
off: the chain is always verified, the host name checked (or, for a listed host, the configured name instead), and a
host not on the list keeps httpx's defaults. The handshake tests run a real TLS server on 127.0.0.1 with throwaway
certificates (cryptography, already installed with pdfminer.six); no network."""
from __future__ import annotations

import datetime as dt
import socket
import ssl
import threading

import httpx
import pytest

from infra_tracker import http


def test_hosts_file_lists_each_exception_with_reason_and_date():
    hosts = http.tls_hosts()
    assert {"konkanrailway.com", "mpmetrorail.com", "mprdc.gov.in", "msrdc.in"} <= set(hosts)
    for h, e in hosts.items():
        assert e["reason"] and len(e["checked"]) == 10 and (e["legacy_renegotiation"] or e["cert_name"] or e["ciphers"]), h
    assert hosts["msrdc.in"] == {**hosts["msrdc.in"], "cert_name": "mahaonline.gov.in", "legacy_renegotiation": False}
    assert "aprdc.ap.gov.in" not in hosts  # an expired certificate never goes on the list


def test_bad_entries_are_refused(tmp_path):
    for body in ('[[host]]\nhost = "a.in"\nreason = "x"\nchecked = "2026-12-17"\n',  # no exception named
                 '[[host]]\nhost = "a.in"\nlegacy_renegotiation = true\nchecked = "2026-12-17"\n',  # no reason
                 '[[host]]\nhost = "a.in"\ncert_name = "*.b.in"\nreason = "x"\nchecked = "2026-12-17"\n',  # wildcard
                 '[[host]]\nhost = "a.in"\nciphers = "ALL:eNULL"\nreason = "x"\nchecked = "2026-12-17"\n'):  # any list

        p = tmp_path / "hosts.toml"
        p.write_text(body)
        with pytest.raises(ValueError):
            http.tls_hosts(p)
    assert http.tls_hosts(tmp_path / "missing.toml") == {}


def test_legacy_host_keeps_full_verification():
    ctx = http.ssl_context_for("mprdc.gov.in")
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname
    assert ctx.options & ssl.OP_LEGACY_SERVER_CONNECT
    assert not ctx.verify_flags & ssl.VERIFY_X509_PARTIAL_CHAIN
    # a host not on the list gets no context of its own (httpx's default) and the shared context never the option
    assert http.ssl_context_for("example.org") is None
    assert not http.tls_context().options & ssl.OP_LEGACY_SERVER_CONNECT
    assert http.tls_context().check_hostname


def test_cipher_host_keeps_full_verification_and_tls12():
    """ir.indianrailways.gov.in offers only RSA key-exchange suites: OpenSSL's DEFAULT list, nothing else changes."""
    hosts = http.tls_hosts()
    assert hosts["ir.indianrailways.gov.in"]["ciphers"] == "DEFAULT"
    ctx = http.ssl_context_for("ir.indianrailways.gov.in")
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname
    assert not ctx.verify_flags & ssl.VERIFY_X509_PARTIAL_CHAIN
    assert ctx.minimum_version >= ssl.TLSVersion.TLSv1_2
    assert not ctx.options & ssl.OP_LEGACY_SERVER_CONNECT
    names = {c["name"] for c in ctx.get_ciphers()}
    assert "AES128-GCM-SHA256" in names  # the suite the server offers
    assert not any("NULL" in n or "EXP" in n or n.startswith("ADH") for n in names)
    assert "AES128-GCM-SHA256" not in {c["name"] for c in http.tls_context().get_ciphers()}  # others keep Python's list
    with pytest.raises(ValueError):
        http.tls_context(ciphers="ALL:eNULL")


def test_cert_name_host_verifies_chain_and_the_configured_name():
    ctx = http.ssl_context_for("msrdc.in")
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.sslsocket_class.expected_cert_name == "mahaonline.gov.in"
    assert ctx.sslobject_class.expected_cert_name == "mahaonline.gov.in"
    assert not ctx.options & ssl.OP_LEGACY_SERVER_CONNECT


def test_cert_name_check_is_exact():
    cert = {"subjectAltName": (("DNS", "*.mahaonline.gov.in"), ("DNS", "mahaonline.gov.in"))}
    http.check_cert_name(cert, "mahaonline.gov.in")
    for bad in ("msrdc.in", "x.mahaonline.gov.in", "gov.in"):
        with pytest.raises(ssl.SSLCertVerificationError):
            http.check_cert_name(cert, bad)
    with pytest.raises(ssl.SSLCertVerificationError):
        http.check_cert_name({}, "mahaonline.gov.in")


def test_client_mounts_a_transport_only_for_listed_hosts():
    c = http.PoliteClient("t", store=False)
    try:
        default = c.client._transport
        for host in ("mprdc.gov.in", "msrdc.in"):
            t = c.client._transport_for_url(httpx.URL(f"https://{host}/robots.txt"))
            assert t is not default
            t2 = c.client._transport_for_url(httpx.URL(f"https://{host}:443/1307/Home"))  # msrdc.in's redirect
            assert t2 is t
        assert c.client._transport_for_url(httpx.URL("https://example.org/")) is default
        assert c.client._transport_for_url(httpx.URL("https://sub.mprdc.gov.in/")) is default
    finally:
        c.close()
    # a caller's own transport (tests, pinned intermediates) serves every host: no mounts
    mock = httpx.MockTransport(lambda r: httpx.Response(200))
    c = http.PoliteClient("t", store=False, transport=mock)
    try:
        assert c.client._transport_for_url(httpx.URL("https://msrdc.in/")) is mock
    finally:
        c.close()


def test_robots_text_honours_a_byte_order_mark():
    body = "User-agent: *\r\nDisallow: /private/\r\n"
    for raw in (b"\xff\xfe" + body.encode("utf-16-le"), body.encode("utf-8-sig"), body.encode()):
        assert http.robots_text(httpx.Response(200, content=raw)).strip().splitlines()[1] == "Disallow: /private/"
    assert http._host_key("MSRDC.in:443") == http._host_key("msrdc.in") == "msrdc.in"


# --- a real handshake against a local server -------------------------------------------------------------------------

def _certs(tmp_path, names: list[str], tag: str):
    """(ca.pem, leaf.pem, key.pem) of a throwaway CA and a leaf for `names` (subjectAltName)."""
    pytest.importorskip("cryptography")
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    now = dt.datetime.now(dt.timezone.utc)
    ca_key, key = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"test root {tag}")])
    ca = (x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name).public_key(ca_key.public_key())
          .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(days=1))
          .not_valid_after(now + dt.timedelta(days=2))
          .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
          .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True,
                                       content_commitment=False, key_encipherment=False, data_encipherment=False,
                                       key_agreement=False, encipher_only=False, decipher_only=False), critical=True)
          .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
          .sign(ca_key, hashes.SHA256()))
    leaf = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, names[0])]))
            .issuer_name(ca_name).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=2))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(n) for n in names]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .sign(ca_key, hashes.SHA256()))
    pem = serialization.Encoding.PEM
    paths = [tmp_path / f"{tag}-{n}.pem" for n in ("ca", "leaf", "key")]
    paths[0].write_bytes(ca.public_bytes(pem))
    paths[1].write_bytes(leaf.public_bytes(pem))
    paths[2].write_bytes(key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return paths


@pytest.fixture
def tls_server(tmp_path):
    """A TLS server on 127.0.0.1 presenting a certificate for platform.test (its hosting platform's name); yields
    (port, ca path, untrusted ca path)."""
    ca, leaf, key = _certs(tmp_path, ["platform.test", "*.platform.test"], "good")
    other_ca, _, _ = _certs(tmp_path, ["platform.test"], "other")
    sctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    sctx.load_cert_chain(leaf, key)
    srv = socket.create_server(("127.0.0.1", 0))
    stop = threading.Event()

    def serve():
        srv.settimeout(0.2)
        while not stop.is_set():
            try:
                conn, _ = srv.accept()
            except OSError:
                continue
            try:
                with sctx.wrap_socket(conn, server_side=True) as s:
                    s.recv(1)
            except (OSError, ssl.SSLError):
                pass

    th = threading.Thread(target=serve, daemon=True)
    th.start()
    yield srv.getsockname()[1], str(ca), str(other_ca)
    stop.set()
    th.join(2)
    srv.close()


def _handshake(ctx: ssl.SSLContext, port: int, server_hostname: str) -> None:
    with socket.create_connection(("127.0.0.1", port), timeout=5) as raw:
        with ctx.wrap_socket(raw, server_hostname=server_hostname) as s:
            s.sendall(b"x")


def test_handshake_expected_name_passes_wrong_name_and_untrusted_chain_fail(tls_server, tmp_path):
    port, ca, other_ca = tls_server
    empty = tmp_path / "no-pins"
    empty.mkdir()
    # the site's own name is not on the certificate: refused by the normal check ...
    with pytest.raises(ssl.SSLCertVerificationError):
        _handshake(http.tls_context(cafile=ca, tls_dir=empty), port, "site.test")
    # ... accepted when the certificate carries the configured name (SNI stays the site's own) ...
    _handshake(http.tls_context(cafile=ca, tls_dir=empty, cert_name="platform.test"), port, "site.test")
    # ... refused for any other configured name ...
    with pytest.raises(ssl.SSLCertVerificationError):
        _handshake(http.tls_context(cafile=ca, tls_dir=empty, cert_name="elsewhere.test"), port, "site.test")
    # ... and the chain is still verified: the right name under an untrusted root fails
    with pytest.raises(ssl.SSLCertVerificationError):
        _handshake(http.tls_context(cafile=other_ca, tls_dir=empty, cert_name="platform.test"), port, "site.test")
    # a host with its own name on the certificate keeps the normal check, which passes
    _handshake(http.tls_context(cafile=ca, tls_dir=empty), port, "platform.test")
