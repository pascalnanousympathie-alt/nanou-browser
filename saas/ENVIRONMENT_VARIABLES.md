# Variables de la Preview

Ne transmettre aucune valeur privée au dépôt, à un journal ou dans le chat. Utiliser un coffre limité aux fonctions de test.

| Nom | Rôle |
|---|---|
| ORIGIN | Origine HTTPS du seul brouillon autorisé, sans barre finale |
| DATABASE_URL | PostgreSQL isolé avec TLS vérifié et schema.sql appliqué |
| GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET | Client web de test Nanou, redirection ORIGIN/api/callback |
| NANOU_OWNER_ID | ID issu du profil Nanou après validation de l’identité |
| NANOU_MCP_URL, NANOU_AGENT_API_KEY | Hôte HTTPS dédié avec chemin /mcp et clé de service de test |
| NANOU_OAUTH_ISSUER, NANOU_OAUTH_JWKS_URL, NANOU_OAUTH_RESOURCE | Émetteur et métadonnées du serveur Python |
| NANOU_OAUTH_OWNER_SUB, NANOU_OAUTH_CLIENT_ID, NANOU_OAUTH_SCOPE | Sujet autorisé, client et portée du serveur Python |
| STRIPE_SECRET_KEY, STRIPE_WEBHOOK_SECRET | Sandbox Stripe uniquement |
| PAYPAL_SANDBOX_ID, PAYPAL_SANDBOX_SECRET, PAYPAL_SANDBOX_WEBHOOK | Client de test et identifiant du webhook PayPal |
| NANOU_SQLITE, NANOU_LOCAL_TEST | Local uniquement. Ne pas configurer sur un hébergeur |
| CHROME, PYTHON, PREVIEW_URL | Chemins des exécutables et URL pour scripts QA |
| NANOU_TEST_PG | Créé par tests/postgres.sh pour une instance temporaire uniquement |
