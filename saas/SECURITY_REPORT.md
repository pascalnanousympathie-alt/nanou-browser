# Revue défensive — portée limitée

Le répertoire public ne contient ni configuration serveur ni clé. Les fichiers de données, environnements et caches sont exclus. L’accès à la page /admin charge le navigateur d’application. L’API distincte contrôle les rôles et les suspensions. Une réponse 200 de la page ne donne aucun privilège.

Les tests utilisent deux comptes locaux. Ils couvrent l’origine des requêtes, la révocation, le contrôle du rôle propriétaire, la suspension, les coupons, la liaison des commandes et le refus de réutilisation de l’état OAuth. Les cookies de session sont HttpOnly, SameSite=Lax et Secure sous HTTPS. Requêtes SQL paramétrées et mises à jour conditionnelles. Le journal des opérations utilise une clé primaire (uid, operation). Les URL du navigateur sont vérifiées par l’agent, y compris la résolution DNS. Le test de navigation externe a rencontré un refus de destination publique. Aucun affaiblissement du filtre ni désactivation de TLS.

Points critiques avant toute utilisation multiutilisateur

- L’agent Python fonctionne avec une identité de service. Les 64 refus vérifient uniquement la barrière d’authentification. Ils ne prouvent pas une séparation des droits par outil. Ne pas exposer sa clé ou ses sessions brutes.
- Les contrôles de quota du portail ne couvrent pas les appels directs. Une limitation distribuée, un rapprochement des opérations expirées, une supervision et une politique de purge restent nécessaires.
- Une révocation de session ne clôture pas forcément les onglets distants déjà ouverts. Les droits d’administration et les clés de paiement de test doivent rester séparés.
- Le journal SQL ajouté rend nécessaire la migration préalable de toute base Preview existante. Ne jamais activer des secrets de production sur ces brouillons.
