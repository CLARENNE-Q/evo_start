"""Validation TLS locale pour la chaîne incomplète du serveur EVO-START."""

from functools import cache
from pathlib import Path
import ssl

from homeassistant.util.ssl import create_client_context


@cache
def creer_contexte_ssl() -> ssl.SSLContext:
    """Créer hors de la boucle asyncio un contexte propre à cette intégration.

    Les intermédiaires officiels complètent la chaîne présentée par le serveur.
    Ils ne remplacent pas les racines de confiance de Home Assistant.
    """
    contexte = create_client_context()
    contexte.set_alpn_protocols(["http/1.1"])
    # Python 3.13+ accepte par défaut une chaîne terminée par un intermédiaire
    # du magasin. Exiger ici une chaîne jusqu'à une racine déjà approuvée.
    contexte.verify_flags &= ~ssl.VERIFY_X509_PARTIAL_CHAIN
    contexte.load_verify_locations(
        cafile=str(Path(__file__).parent / "certs" / "letsencrypt-ye2-chain.pem")
    )
    return contexte
