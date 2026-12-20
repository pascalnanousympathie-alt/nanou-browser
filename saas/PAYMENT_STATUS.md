# Paiements et activation des tests

Toutes les offres et remises sont provisoires. Le mode commercial reste fermé. La version source inclut deux intégrations de test USD. Aucune carte réelle, aucun débit et aucune transaction Sandbox officielle.

## PayPal

Créer une application Sandbox avec acheteur et marchand de test distincts si le compte y est éligible. Enregistrer /api/paypal-hook sur le déploiement de test et les événements PAYMENT.CAPTURE.COMPLETED, DENIED et REFUNDED. Renseigner les trois variables de test du coffre. Seule api-m.sandbox.paypal.com est appelée. Le bouton de vérification relit la commande, contrôle le compte, la référence, la devise et le montant, puis demande la capture d’une commande approuvée. Une redirection seule ne déclenche aucune attribution. Les notifications exigent une vérification auprès de PayPal. Tester les remboursements sur la plateforme, la livraison différée et la réconciliation avant de conclure.
[Orders v2](https://developer.paypal.com/api/orders/v2) · [Webhooks](https://developer.paypal.com/api/webhooks/v1)

## Stripe

Suivre PAYMENTS.md pour les événements et clés de test. La configuration est refusée avec une clé de paiement réelle. Les tests utilisent des fixtures et la signature locale du SDK. Ils ne valident pas les conditions d’ouverture d’un compte à Madagascar.

## Madagascar

- [MVola](https://developer.mvola.mg/) — obtenir un accès développeur, demander Merchant Payment en sandbox et le dossier marchand, vérifier la version du contrat, les identifiants de test et les rappels.
- [Orange Money](https://developer.orange.com/apis/om-webpay) — demander au service marchand local l’inscription et le parcours d’essai Web Payment Madagascar.
- [Airtel](https://developers.airtel.africa/) — choisir Madagascar et faire confirmer le produit de collecte et l’accès de test.
- [BNI](https://www.bni.mg/pme/produits/digital) — demander la convention e-commerce Visa/Mastercard, l’environnement de test et les paramètres de contrôle des retours.

Ces quatre canaux ne sont pas raccordés. Ne pas inventer de protocole ni de frais en l’absence des contrats et spécifications. Les devises MGA et EUR ne sont pas activées. Calculer le coût complet par formule sur les données d’usage, les commissions, la fiscalité et les tarifs d’hébergement avant toute décision commerciale. Aucun renouvellement automatique.
