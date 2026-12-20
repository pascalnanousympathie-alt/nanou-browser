# Nanou • Reprise de la Preview

Branche preview/nanou-saas-20261220, base 8a527948d47a5b9432c71975d4e6c25b50d9d80c de pascalnanousympathie-alt/nanou-browser. Le portail Node indépendant conserve le serveur Python FastMCP existant. Les fichiers du portail sont dans saas/. La démo HTML autonome fonctionne sans serveur. Ouvrir Connexion puis la démo. Les exemples de navigation et les montants y sont simulés.

## Installation depuis la racine

Utiliser Node 24, Python 3.12 ou compatible et une machine de test. Aucun compte réel requis pour le parcours local.

```sh
cd saas
npm ci
npm run check
npm run build
npm test
CHROME=/chemin/vers/chromium node tests/browser.mjs
python -m venv .venv
.venv/bin/python -m pip install -r ../agent-service/requirements.txt
.venv/bin/python tests/agent.py
NANOU_LOCAL_TEST=1 npm start
```

Ouvrir http://127.0.0.1:4173 puis /login. SQLite local est initialisé automatiquement. L’option de test crée un compte local temporaire avec une session d’une heure. Laisser le serveur sur la boucle locale. La base de test reste sur disque. Ne jamais activer ce mode sur un hébergement. Les commandes navigateur du compte requièrent un agent configuré. Le mode démo est indépendant.

## Variables exclusivement serveur

Définir les valeurs dans le coffre Preview de l’hébergeur. Ne fournir aucun secret dans un formulaire public, un chat ou le dépôt.

* ORIGIN est l’origine HTTPS exacte sans barre finale. Ne pas accepter plusieurs hôtes sur les mêmes identifiants.
* DATABASE_URL pointe vers un PostgreSQL **dédié** chiffré en transit avec validation de certificat. Initialiser schema.sql avec psql sur la base vide après vérification de la destination. Limiter les droits du rôle applicatif aux tables accounts et access. NANOU_SQLITE est réservé aux essais hors cloud.
* GOOGLE_CLIENT_ID et GOOGLE_CLIENT_SECRET concernent uniquement le client Google de test. Enregistrer ORIGIN suivi de /api/callback. Utiliser l’identifiant du profil Google vérifié dans Paramètres pour NANOU_OWNER_ID après contrôle d’identité.
* NANOU_MCP_URL doit être l’URL HTTPS de l’agent Nanou de test terminée par /mcp. NANOU_AGENT_API_KEY est sa clé privée dédiée. Ne pas utiliser la clé d’un autre service. Bloquer tout accès réseau privé côté agent et soumettre ses protections à une revue avant exposition. Les appels directs à l’agent échappent aux quotas du portail. Ne pas partager ce service avec des utilisateurs réels avant validation de l’isolation des contextes et des autorisations MCP.
* STRIPE_SECRET_KEY de test et STRIPE_WEBHOOK_SECRET de test uniquement. Voir PAYMENTS.md. Sans coffre configuré, laisser le paiement bloqué.

## Déploiement et retour arrière

Utiliser exclusivement un brouillon sur un projet isolé sans publication automatique ni facturation. Pour Netlify, partir de saas/, configurer Node 24, build npm run build, sortie public, fonctions netlify/functions. Vérifier le contexte avant toute opération. Ne jamais publier le brouillon en production. Le fichier vercel.json est une configuration candidate pour une Preview uniquement. Ne pas importer automatiquement la branche en production.

Vérifier /api/health puis le refus de /api/admin hors session, /login, la redirection Google, /dashboard, les quotas et les notifications signées sur le même hôte. Tester les erreurs, les accès concurrents entre comptes et le navigateur distant avant ouverture.

En cas d’incident, retirer le brouillon du trafic, désactiver les intégrations de test et restaurer le précédent brouillon vérifié. Ne pas modifier la branche d’origine. Sauvegarder la base Preview avec pg_dump au format personnalisé vers un volume privé chiffré. Tester pg_restore dans une autre base vide isolée, vérifier les comptes, commandes et soldes, invalider les sessions restaurées avant toute réouverture. Ne jamais écraser la base source. Pour SQLite, arrêter le service avant copie et restaurer sur un chemin neuf.

## Limites avant commercialisation

Les données par compte utilisent un document versionné avec contrôle de concurrence. Le journal SQL conserve les identifiants au-delà des 1 000 événements récents. Le portail peut relire jusqu’à 10 000 mouvements. La remise à zéro suit le mois UTC et les droits payés ont une échéance séparée. Les sessions inactives disparaissent localement après 30 minutes. Vérifier le nettoyage distant et rapprocher les réservations interrompues. La vue administrateur lit au plus 500 comptes et 300 événements d’audit. Ajouter rétention, purge, journal financier durable, limitation distribuée, supervision et reprise PostgreSQL. Les textes juridiques sont provisoires. Les traductions techniques restent à compléter.

Pour cette révision, consulter ENVIRONMENT_VARIABLES.md, PAYMENT_STATUS.md, DEPLOYMENT_STATUS.md et TEST_RESULTS.md. Rejouer CHROME=/chemin/vers/chromium node tests/local.mjs pour les exports et la coupure réseau. Exécuter bash tests/postgres.sh avec initdb et pg_ctl disponibles. Le journal movements doit être créé avant de lancer le service mis à jour.
