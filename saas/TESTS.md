# Nanou Browser Agent AI MCP • 20 décembre 2026

## Résultats locaux

- Node 24.24.0, build du site autonome réussi et tsc --noEmit réussi sur contracts.ts. Le reste de l’interface et du serveur est en JavaScript.
- Huit tests serveur réussis sur huit dans tests/domain.test.js. Une seule des trois réservations concurrentes du dernier crédit est acceptée. Un remboursement sur échec ne crédite pas deux fois. Tests sur deux comptes SQLite, refus d’origine étrangère, refus admin, révocation, plafond simultané, expiration et remise à zéro, copie et réouverture de la base de test.
- Démarrage OAuth construit localement avec client fictif, challenge S256 recalculé et état erroné refusé. Test du verrou de production de l’API, de l’octroi de crédits, de sa trace et du refus d’accès administrateur après suspension.
- SDK Stripe local, signature valide et invalide, répétition d’un événement sans effet. Succès, doublon de confirmation, échec et remboursement intégral exercés sur le moteur avec données synthétiques. Aucun checkout externe ni webhook fournisseur reçu.
- FastMCP original dans Starlette TestClient avec clé éphémère. Deux refus 401, initialize, tools/list (32 outils), resources/list, resources/read de la ressource HTML et tools/call de browser_open_ui réussis. Ce contrôle ne fait pas naviguer les 32 outils et ne lance pas une session ChatGPT.
- Chromium en local, HTML autonome. Accueil, exemple, démo, filtres, huit rubriques, session simulée avec lecture et fermeture, changement MG/EN/FR et sortie. Aucun débordement horizontal détecté ni exception JavaScript aux formats 360 × 800, 390 × 844, 768 × 1024, 1366 × 768 et 1920 × 1080.
- axe-core à 1366 × 768 sur accueil et dashboard de démonstration. Après correction de la hiérarchie des titres, aucune violation remontée sur les deux vues. Aucune certification globale. Icône examinée à 16, 32 et 64 px.
- Corrections apportées pendant la vérification du portail, notamment contrôle de suspension avant lecture admin, regroupement des audits et nettoyage des résultats du navigateur à la sortie.

## Points de reprise

Voir INSTALL.md et PAYMENTS.md. Tests externes restants sur Preview HTTPS isolée, PostgreSQL, authentification Google complète, isolation réelle des navigateurs, reconnexion réseau, persistance distante, contrôle des droits par outil, formulaire dans ChatGPT, authentification MCP OAuth et achats de test officiels. Pas de mesure de charge, de marge réelle ou de conformité. Aucun déploiement de production ni paiement réel.
