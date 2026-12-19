# Correctif TLS EVO-START 2.0.1

Le serveur shk.topm2m.net fournit seulement son certificat serveur (constat du 19 décembre 2026). Le fichier certs/letsencrypt-ye2-chain.pem fournit les intermédiaires officiels manquants : YE2, Root YE signé par X2, X2 signé par X1.

Sources HTTPS officielles :
- https://letsencrypt.org/certs/gen-y/int-ye2.pem
- https://letsencrypt.org/certs/gen-y/root-ye-by-x2.pem
- https://letsencrypt.org/certs/gen-y/root-x2-by-x1.pem
- https://letsencrypt.org/certificates/

Le contexte est indépendant de celui partagé par Home Assistant. Les racines de confiance HA sont conservées. CERT_REQUIRED, la vérification du nom et les règles strictes X.509 restent actives. PARTIAL_CHAIN est désactivé pour empêcher que les intermédiaires ajoutés deviennent des points de confiance autonomes. Aucun certificat serveur n’est épinglé ou ajouté au magasin. Le contexte est construit dans un exécuteur pour éviter les accès disque dans la boucle asyncio. Aucun téléchargement de certificats n’a lieu à l’exécution.

Depuis la version 2.0.1, ce correctif et le bundle sont distribués avec le module par HACS. Les intermédiaires ont une durée de validité limitée : mettre à jour le bundle officiel si l’émetteur change et que le serveur présente encore une chaîne incomplète. YE2 expire le 2 septembre 2028. Une chaîne complète présentée par le serveur continue de fonctionner normalement sans ce problème.
