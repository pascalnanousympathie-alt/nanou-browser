# Nanou · Papi NBSBX

Ny module `papi_live.billing_app` dia API an’ny tranonkala ivelany. Tsy ampidirina ao amin’ny MCP, ny navigateur an’ny tompony na ny Sandbox. Tsy misy service manomboka azy ho azy. Tsy mampandeha na manova ny serveur ny fametrahana ity kaody ity ao GitHub.

## Alohan’ny hampiasana

- Hamarino ao amin’ny Papi ny mode production sy ny zo handray vola. Hamarino ny dossier, ny fifanarahana sy ny fandoavana ho an’ny mpivarotra. Aza averina ny asa QA na ny callback Sandbox amin’ity boutique ity.
- Manomeza base vaovao `nanou_browser_billing_live` sy rôle `nanou_billing_runtime` tsy tompon’ny base ary tsy manana zo hamorona rôle na tabilao. Ny tompon’andraikitra amin’ny migration no mampihatra ny 001_billing.sql. Mila connexion TLS verify-full sy channel binding. Aza ampiasaina ny kaonty sy angona andrana.
- Ny serveur LIVE irery no mandray ny paramètres an’ny Payments avy amin’ny fitahirizana voaaro. Tsy misy tarif na fe-potoana voatendry mialoha. Mila fankatoavana momba ny vidiny, isan’andro, contact, fepetra, reimbursement ary anaran’ny mpivarotra. Hamarino amin’ny mpanome tolotra ny fisian’ny isTestMode=false amin’ny valin’ny GET. Tsy mamoaka rohy ny code raha tsy misy io porofo io.
- Mila HTTPS sy login azo foanana isaky ny fangatahana. Ny resolve(request) dia mamerina TenantContext sy ny anaran’ny mpanjifa voamarina rehefa nahazo alalana hampita azy any Papi. Aza manaiky identité avy amin’ny navigateur. Fero ny tahan’ny fangatahana, ny haben’ny body ary ny fe-potoana. Aza tehirizina ao amin’ny logs ny URL fandoavana na ny atin’ny fangatahana sy valiny.

## Fifandraisana

Alefa amin’ny POST JSON avy amin’ny site ivelany ao amin’ny /billing/papi/ ny account, checkout ary verify. Ny checkout dia mitaky fankatoavana vaovao avy amin’ny mpandoa sy ny vidiny ary faharetana aseho aminy. Tazomy ny request UUID iray mandra-pahazoana valiny mazava. Ny Papi Hosted Checkout no misafidy sy manatanteraka ny fandoavana. Ny notify dia natao ho an’ny Papi irery. Ny sonia sy ny valin’ny GET amin’ny Papi dia hamarinina alohan’ny fanomezana zo amin’ny alalan’ny callback. Ny verify dia azon’ilay kaonty tompony atao amin’ny GET voamarina ataon’ny serveur. Tsy misy POST faharoa rehefa tsy mazava ny valin’ny famoronana. Aza raisina ho porofo ny fiverenan’ny navigateur eo amin’ny site.

Mbola mila fanamarinana ny intégration amin’ny portail sy ny session tena izy, famerenam-bola, fanaraha-maso, backup, notification sy rapprochement maharitra. Raha misy olana dia ajanony ny famoronana vaovao ary tohizo ny fanamarinana ireo efa nandoa. Aza avadika ho serveur andrana ny base LIVE.

[Checkout](https://docs.papi.mg/fr/docs/api/payment-link/create-payment-link/) · [Vérification](https://docs.papi.mg/fr/docs/api/payment-link/get-payment-link-status/) · [Notification](https://docs.papi.mg/fr/docs/developper-guide/securing-notifications/)

## Pejy ho an’ny mpanjifa

Ny GET /billing/ dia mitaky session voamarina avy amin’ny tranonkala. Tsy mampiasa ny identité an’ny tompon’ny MCP izy. Tsy maintsy tafiditra ao amin’ny image an’ilay service web ny index.html, account.js ary account.css eto amin’ity lahatahiry ity. Tsy voatahiry ao amin’ny localStorage ny rohy fandoavam-bola. Ny ID an’ny tolotra dia ampitahaina amin’ny kaonty sy ny vidiny ankehitriny isaky ny fanekena.

Commande iray misokatra isaky ny kaonty no avelan’ny PostgreSQL. Afaka mamerina ny rohy amin’ny alalan’ny Hamarino na tohizo ny tompony raha ACTIVE ny lien ary tsy misy paiement miandry. Raha nolavina ny famoronana dia avela hanitsy ny fangatahana. Raha tsy fantatra ny valiny dia tsy mandefa baiko fanindroany ho azy ny serveur. Raha tsy mbola nifamatotra tamin’ny rohy ilay commande ary nanamafy ny GET fa tsy misy azy rehefa afaka 65 minitra, dia azo akatona. Raha efa nifamatotra kosa izy dia mila fanamarinana fanampiny rehefa tsy hita. Tsy mitovy amin’ny fanamarinana fandoavam-bola ny fanakatonana commande.

Ny agent-service/ci/test_billing_chromium.py dia fitsapana Chromium mitokana amin’ny PostgreSQL vonjimaika sy mpizara Papi natao simulation. Tsy mila clé na kaonty Papi tena izy.
