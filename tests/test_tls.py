"""Vérifications TLS exécutées dans le conteneur Home Assistant, sans compte API."""

import contextlib
from datetime import datetime, timedelta, timezone
import importlib.util
import os
from pathlib import Path
import socket
import ssl
import tempfile
import threading
import unittest

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from homeassistant.util.ssl import get_default_context

MODULE = Path(__file__).resolve().parents[1] / "custom_components/evo_start/tls.py"
spec = importlib.util.spec_from_file_location("evo_start_tls_under_test", MODULE)
tls = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tls)
HOST = "shk.topm2m.net"


@contextlib.contextmanager
def serveur_local(certificat, cle):
    """Présenter un certificat de test sur une socket locale éphémère."""
    with tempfile.TemporaryDirectory() as directory:
        certfile = Path(directory) / "cert.pem"
        keyfile = Path(directory) / "key.pem"
        certfile.write_bytes(certificat.public_bytes(serialization.Encoding.PEM))
        keyfile.write_bytes(cle.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ))
        serveur = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        serveur.load_cert_chain(certfile, keyfile)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            listener.settimeout(5)

            def accepter():
                try:
                    with listener.accept()[0] as connexion:
                        with serveur.wrap_socket(connexion, server_side=True):
                            pass
                except (ssl.SSLError, OSError):
                    pass  # Le client doit refuser les certificats invalides.

            thread = threading.Thread(target=accepter, daemon=True)
            thread.start()
            try:
                yield listener.getsockname()
            finally:
                thread.join(timeout=6)


class ValidationTLS(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.leaf_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        now = datetime.now(timezone.utc)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test root")])
        cls.root = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(cls.root_key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=2)).not_valid_after(now + timedelta(days=2))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(cls.root_key.public_key()), critical=False)
            .sign(cls.root_key, hashes.SHA256()))

    def certificat(self, expire=False):
        now = datetime.now(timezone.utc)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
        return (x509.CertificateBuilder().subject_name(name).issuer_name(self.root.subject)
            .public_key(self.leaf_key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=2))
            .not_valid_after(now - timedelta(days=1) if expire else now + timedelta(days=1))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(self.root_key.public_key()), critical=False)
            .sign(self.root_key, hashes.SHA256()))

    def contexte_local(self, approuver_racine=True):
        # Contexte indépendant : ne jamais ajouter notre CA de test au contexte
        # de production mis en cache.
        tls.creer_contexte_ssl.cache_clear()
        contexte = tls.creer_contexte_ssl()
        tls.creer_contexte_ssl.cache_clear()
        if approuver_racine:
            contexte.load_verify_locations(cadata=self.root.public_bytes(serialization.Encoding.PEM).decode())
        return contexte

    def connexion_locale(self, contexte, certificat, hostname="localhost"):
        with serveur_local(certificat, self.leaf_key) as adresse:
            with socket.create_connection(adresse, timeout=5) as connexion:
                with contexte.wrap_socket(connexion, server_hostname=hostname):
                    pass

    def test_configuration_isolee_et_stricte(self):
        global_context = get_default_context()
        before = (global_context.verify_flags, global_context.cert_store_stats())
        contexte = tls.creer_contexte_ssl()
        self.assertIsNot(contexte, global_context)
        self.assertEqual(contexte.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(contexte.check_hostname)
        self.assertFalse(contexte.verify_flags & ssl.VERIFY_X509_PARTIAL_CHAIN)
        self.assertTrue(contexte.verify_flags & ssl.VERIFY_X509_STRICT)
        self.assertEqual(before, (global_context.verify_flags, global_context.cert_store_stats()))

    @unittest.skipUnless(os.environ.get("RUN_LIVE_TLS_TESTS") == "1", "Optional live TLS test")
    def test_serveur_evo_start_valide(self):
        with socket.create_connection((HOST, 443), timeout=10) as connexion:
            with tls.creer_contexte_ssl().wrap_socket(connexion, server_hostname=HOST) as securisee:
                self.assertTrue(securisee.getpeercert())

    @unittest.skipUnless(os.environ.get("RUN_LIVE_TLS_TESTS") == "1", "Optional live TLS test")
    def test_intermediaires_seuls_ne_sont_pas_des_racines(self):
        contexte = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        contexte.verify_flags &= ~ssl.VERIFY_X509_PARTIAL_CHAIN
        contexte.load_verify_locations(cafile=str(MODULE.parent / "certs/letsencrypt-ye2-chain.pem"))
        with self.assertRaises(ssl.SSLCertVerificationError):
            with socket.create_connection((HOST, 443), timeout=10) as connexion:
                contexte.wrap_socket(connexion, server_hostname=HOST)

    def test_intermediaire_local_sans_racine_refuse(self):
        """Un intermédiaire ajouté au magasin ne devient pas une racine."""
        now = datetime.now(timezone.utc)
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test intermediate")])
        intermediate = (x509.CertificateBuilder().subject_name(name)
            .issuer_name(self.root.subject).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=1))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(self.root_key.public_key()), critical=False)
            .sign(self.root_key, hashes.SHA256()))
        leaf = (x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")]))
            .issuer_name(name).public_key(self.leaf_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=1))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(key.public_key()), critical=False)
            .sign(key, hashes.SHA256()))
        contexte = self.contexte_local(False)
        contexte.load_verify_locations(cadata=intermediate.public_bytes(serialization.Encoding.PEM).decode())
        with self.assertRaises(ssl.SSLCertVerificationError):
            self.connexion_locale(contexte, leaf)

    def test_certificat_local_valide(self):
        self.connexion_locale(self.contexte_local(), self.certificat())

    def test_mauvais_nom_refuse(self):
        with self.assertRaises(ssl.SSLCertVerificationError) as erreur:
            self.connexion_locale(self.contexte_local(), self.certificat(), "incorrect.example")
        self.assertEqual(erreur.exception.verify_code, 62)

    def test_certificat_expire_refuse(self):
        with self.assertRaises(ssl.SSLCertVerificationError) as erreur:
            self.connexion_locale(self.contexte_local(), self.certificat(expire=True))
        self.assertEqual(erreur.exception.verify_code, 10)

    def test_racine_inconnue_refusee(self):
        with self.assertRaises(ssl.SSLCertVerificationError):
            self.connexion_locale(self.contexte_local(False), self.certificat())


if __name__ == "__main__":
    unittest.main(verbosity=2)
