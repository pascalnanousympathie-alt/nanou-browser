# Paiements • évaluation à Madagascar

Les montants sont provisoires, en USD. Ne pas activer le commerce. Les coûts de calcul, stockage, réseau, assistance, fiscalité, frais fixes et commissions du contrat marchand restent à obtenir. Calculer la marge sur essais mesurés par formule avant validation.

## Intégration de test

billing.js sépare la création du checkout et la réception des événements du moteur de droits. Le mode Stripe est complété par PayPal Sandbox dans paypal.js. Voir PAYMENT_STATUS.md. Cela ne confirme aucune éligibilité marchande locale. Le checkout carte couvre 30 jours ou 365 jours à douze mensualités, sans prélèvement récurrent. Les retours navigateur ne délivrent aucun droit. Un abandon peut rester en attente jusqu’à expiration.

Configurer uniquement un webhook de test sur /api/webhook avec checkout.session.completed, checkout.session.expired, checkout.session.async_payment_failed et charge.refunded. Garder le corps brut pour la signature. Contrôler la référence, le montant, la devise et l’état relu côté serveur. Tester succès, refus, doublon, expiration et remboursement intégral dans le bac à sable officiel avant utilisation. Le remboursement est constaté, jamais déclenché par le portail. Pas de devises MGA ou EUR actives.

## Pistes officielles à confirmer avec le titulaire

* [MVola](https://www.mvola.mg/wp-content/uploads/2025/11/MVola-Catalogue-BToB-2025.pdf#page=16) propose une API. Demander les conditions entreprise et l’accès au parcours de test.
* [Orange Money Web Payment](https://developer.orange.com/apis/om-webpay) inclut Madagascar. Obtenir le statut marchand local et la validation de l’opérateur.
* [Airtel Africa](https://developers.airtel.africa/) permet la sélection de Madagascar. Confirmer le produit de collecte, les justificatifs et les callbacks autorisés.
* [BNI Madagascar](https://www.bni.mg/pme/produits/digital) propose une piste d’encaissement Visa et Mastercard. Demander un contrat e-commerce, les tarifs et les moyens de test.
* [PayPal Madagascar](https://www.paypal.com/MG/legalhub/paypal/useragreement-full?locale.x=en-MG) nécessite une vérification des fonctionnalités de réception et retrait du compte concerné.

Aucun de ces cinq canaux n’est intégré. Pour chaque futur adaptateur, conserver une référence unique, le prix serveur figé, la vérification officielle des notifications, la relecture de la transaction et un journal de remboursement idempotent.
