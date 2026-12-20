# Redémarrage et retour arrière

Télécharger le ZIP, entrer dans saas et suivre INSTALL.md. Exécuter npm ci, npm run check, npm run build et npm test. Le rapport de référence actuel est TEST_RESULTS.md. Récupérer la branche Preview exacte et comparer son SHA avant toute écriture.

Pour PostgreSQL, installer les binaires serveur et openssl sur une machine isolée. Lancer bash tests/postgres.sh sous un utilisateur non privilégié. Le script crée un cluster privé aléatoire, redémarre le serveur et contrôle la copie des données synthétiques. Pour les données réelles de test, sauvegarder avec pg_dump -Fc sur un volume privé chiffré, restaurer avec pg_restore dans une nouvelle base vide. Ne pas copier les sessions actives à la réouverture. Comparer les soldes et références avant tout changement d’ORIGIN.

Repli Netlify en cas de panne du nouveau brouillon — retirer de la diffusion le lien défectueux et revenir au lien du brouillon vérifié précédent sans le promouvoir. Désactiver les intégrations de test concernées, conserver les journaux expurgés et revenir à une copie séparée de la base compatible. Restaurer les callbacks OAuth et webhooks de test sur une seule origine. Aucune action sur le site principal.
