# Ordre de reprise

1. Comparer le dernier déploiement avec le commit source via tests/check-preview.sh. Ne publier que par netlify deploy --draft, jamais comme déploiement principal.
2. Obtenir une base dédiée sans dépassement possible. Tester schema.sql, verrouillage, rotation des sauvegardes chiffrées, purge et restauration complète avec pg_restore. Épingler ORIGIN.
3. Configurer le client OAuth Nanou dans la console du fournisseur. Valider l’adresse exacte /api/callback, annulation, révocation et deux comptes réels. La récupération et le second facteur dépendent du fournisseur.
4. Isoler les sessions de l’agent par identité. Soumettre aussi les appels MCP directs aux quotas. Valider l’accès réseau public avec les protections DNS actives, l’installation dans ChatGPT, les deux modes Android et le nettoyage des sessions à distance.
5. Exécuter les essais marchands selon PAYMENT_STATUS.md. Finaliser l’annulation explicite, les événements en retard, les conversions, les coûts Cloud et marges. Ne pas ouvrir le commerce avec les prix actuels.
6. Revoir les traductions techniques, la navigation clavier, les pages légales, la disponibilité, la charge et l’installation PWA. Compléter l’historique hors fenêtre du portail, les rapports financiers et la politique de rétention.
