# Validation Nanou — 20 décembre 2026

## Décompte

Les unités ci-dessous sont des scénarios, sans additionner leurs assertions et sans compter les relances. Le tableau distingue contrôles applicatifs, essais d’environnement et prérequis absents.

| Groupe | Réussis | Échoués | Non exécutés |
|---|---:|---:|---:|
| Node, tests/domain.test.js | 14 | 0 | 0 |
| Chromium local, parcours démo sur cinq résolutions | 5 | 0 | 0 |
| Accessibilité axe-core, deux vues | 2 | 0 | 0 |
| HTTP local avec compte et export, puis reconnexion et déconnexion | 2 | 0 | 0 |
| PostgreSQL isolé, concurrence puis redémarrage et copie logique | 2 | 0 | 0 |
| MCP local, deux refus initiaux, cinq méthodes, matrice et découverte OAuth regroupés en huit contrôles | 8 | 0 | 0 |
| Premier brouillon, disponibilité HTTPS des pages publiques et des ressources | 1 | 0 | 0 |
| Browser MCP vers example.org et Chromium terminal vers le brouillon | 0 | 2 | 0 |
| Scénarios externes ci-dessous | 0 | 0 | 12 |
| Total | 34 | 2 | 12 |

Build et TypeScript réussis en complément. TypeScript porte sur les contrats et la prévision. Installation npm ci réussie pour les 21 dépendances dans un répertoire vierge. Le chronométrage des accès via le réseau de test ne constitue pas une mesure de performance utilisateur.

## Preuves

- npm test vérifie notamment les quotas, les rôles, OAuth local, l’isolation, les notifications synthétiques, les coupons et les contrats de commandes PayPal. Aucun débit ni capture externe.
- tests/browser.mjs a passé 360 × 800, 390 × 844, 768 × 1024, 1366 × 768 et 1920 × 1080 sans exception JavaScript. Les deux audits à 1366 px ne signalent aucune violation. tests/local.mjs confirme le téléchargement CSV, la génération d’un PDF du dashboard, la panne réseau et le retour du même compte.
- PostgreSQL 19.0 sur boucle locale, dernier crédit attribué à une seule des huit écritures. Deux comptes isolés. Redémarrage puis duplication contrôlée des lignes de comptes et mouvements dans un autre schéma. Ce test ne couvre pas une reprise intégrale pg_dump.
- tests/agent.py lance le vrai serveur FastMCP en mémoire avec une identité temporaire. Le premier groupe vérifie deux rejets 401. Cinq méthodes sont vérifiées avec un appel inoffensif de browser_open_ui. La matrice de 32 schémas comprend 64 refus additionnels. Les deux URL de métadonnées OAuth retournent la ressource de test configurée. Aucune identité Google réelle.
- tests/remote.sh a signalé une destination non publique à la création de session. tests/preview.mjs a reçu ERR_CERT_AUTHORITY_INVALID avec le Chromium du terminal. Les protections sont conservées. Les accès curl via HTTPS vérifié sont distincts.

## Douze scénarios non exécutés

1. Migration PostgreSQL distante de Preview.
2. Restauration complète pg_dump et pg_restore.
3. Connexion Google réelle.
4. Révocation de deux comptes Google réels.
5. Formulaire dans ChatGPT avec OAuth MCP.
6. Isolation de deux navigateurs Cloud et nettoyage après perte réseau.
7. Android visible.
8. Android headless.
9. Succès Sandbox marchand officiel.
10. Refus ou annulation Sandbox officielle.
11. Livraison et répétition d’un webhook officiel et remboursement complet.
12. Installation PWA et mesure de charge sur appareil réel.

Les contrôles commerciaux et les frais de tiers ne font pas partie des tests passés. Ne pas promouvoir en production.
