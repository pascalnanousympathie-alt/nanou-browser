# Netlify — nanou-browser-ai-preview

Projet e1e688de-d6a8-4dcd-b561-811f2dbac531, contexte deploy-preview. Aucun déploiement de production. Premier brouillon public vérifié le 20 décembre 2026.

- [Accueil](https://6b27acc70dc4eb5ad475393e--nanou-browser-ai-preview.netlify.app/)
- [Espace](https://6b27acc70dc4eb5ad475393e--nanou-browser-ai-preview.netlify.app/dashboard)
- [Administration](https://6b27acc70dc4eb5ad475393e--nanou-browser-ai-preview.netlify.app/admin)
- [Connexion](https://6b27acc70dc4eb5ad475393e--nanou-browser-ai-preview.netlify.app/login)
- [Documentation](https://6b27acc70dc4eb5ad475393e--nanou-browser-ai-preview.netlify.app/documentation)
- [État réel](https://6b27acc70dc4eb5ad475393e--nanou-browser-ai-preview.netlify.app/api/health)

La configuration de visibilité retenue vise les brouillons hors production du projet dédié. Les pages HTML sont publiques et les routes applicatives sont protégées. L’API de santé a retourné db, google, mcp et stripe à false. La page de connexion donne accès à la démo. Aucun endpoint MCP distant n’a été validé. L’agent est un service Python séparé.

Le premier brouillon contient la version précédant le journal SQL et PayPal. Utiliser bash tests/check-preview.sh suivi de l’origine HTTPS sans barre finale pour comparer les fichiers. Depuis saas, après npm run build, utiliser uniquement netlify deploy --draft --no-build --dir public --functions netlify/functions --site e1e688de-d6a8-4dcd-b561-811f2dbac531.
