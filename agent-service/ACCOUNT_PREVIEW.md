# Nanou Browser · Fitsapana alohan’ny famoahana

Tontolo andrana mitokana ihany. Tsy azo ampiasaina hanangonana vola tena izy na hampidirana angona mpanjifa.

## Fizarana andraikitra

- Ny service Papi mitokana no manamarina ny callback sy mamaky ny valin’ny prestataire. Tsisy fanalahidy Papi alefa any amin’ny Chromium na ny MCP. Aza averina ny fanombohana fandoavam-bola raha tsy mazava ny valiny. Ampitahao amin’ny GET avy amin’ny mpanome tolotra aloha. Ny mode direct-sandbox-v1 ankehitriny dia famakiana ny andrana efa misy ihany. Aza averina mandeha ny fanombohana test aorian’ny fanamarinana.
- Ny dashboard ao amin’ny account_site.website dia ho an’ny tranonkala ivelany. Ny serveur no mamorona TenantContext avy amin’ny issuer sy sub voamarina. Mila fidirana azo antoka sy session fohy azo foanana, cookie Secure, HttpOnly, SameSite ary fanamarinana indray rehefa manao asa saro-pady. Aza mametraka azy mivantana eo amin’ny Internet. Ny checkout dia maty raha tsy omena mpampitohy Sandbox. Ampiasao ny sandbox_account.install amin’ny base andrana voatokana alohan’ny fanombohana. Aza manao migration amin’ny base an’ny tompony na amin’ny base webhook efa misy.
- Raràna ny fivarotana abonnement numérique sy ny famindrana crypto ao amin’ny plugin ChatGPT. Tsy apetraka ao amin’ny MCP ny checkout sy ny wallet. Ny zo efa misy ihany no vakiny. Mila fanamarinana misaraka ny fampifandraisana ny fanomezan-jo sy ny fampiharana tena ampiasaina.
- Mila issuer, client OAuth ary audience natokana ho an’ny QA, ary kaonty roa nahazoana alalana. Ny permission sy ny claim voasonia dia zahana isaky ny fangatahana. Tazomy ny fisarahana amin’ny OAuth an’ny tompony. Jereo PUBLIC_RUNTIME.md sy auth0/public_post_login.cjs. Aza mampiasa kaonty na mpivarotra an’ny fikambanana hafa.
- Ny wallet EIP-1193 dia mifandray amin’ny alalan’ny fankatoavan’ny mpampiasa ao amin’ny navigateur. Sepolia 11155111 irery. Ny mpizara no mifidy ny vidin’andrana sy adiresy vaovao tsy nisy nampiasa isaky ny faktiora. Tsy ilaina ny clé privée. Omena ny website ny reserve sy ReadOnlySepolia rehefa misy mpandray sy RPC HTTPS azo itokisana. Tsy manome PRO ny adiresy mifandray na ny hash fotsiny. Tsy misy fandefasana vola. Ny bokotra fanapahana dia manala ny fifandraisana eto an-toerana. Ao amin’ny wallet mihitsy no anesorana ny alalana nomena ny site.

## Drafitra ho an’ny mpampiasa

**Fampiasana.** Midira amin’ny kaontinao. Jereo ny isan’ny asa lany sy sisa. Ny fitsapana PRO dia maharitra 30 andro ary tsy misy fakana vola ho azy. Raha tsy manavao dia miverina Free. Tsy vidiny ampahibemaso ny sandan’ny andrana. Aza mampiditra angona tena izy amin’ny kaonty andrana.

**Tsiambaratelo.** Tehirizina misaraka ny fanondroana kaonty, fanisana asa, tantaran’ny fandoavam-bola sy fangatahana fanampiana. Mila fanekena manokana ny fitahirizana profil voafina. Mandehana any amin’ny Profil mba hanaisotra azy. Ny fangatahana famafana kaonty dia miandry fanamarinana. Tsy midika ho famafana avy hatrany ny fandraisana ny fangatahana. Tsy voafafa amin’izany ny kaonty ao amin’ny tranonkala notsidihina.

**Famerenam-bola sy fanampiana.** Fidio ny reçu mifandraika amin’ny commande, dia alefaso indray mandeha ny fangatahana. Afaka mijery ny satan’ny fangatahana eo amin’ny dashboard ianao. Tsy fanamarinana fa efa naverina ny vola ny fanoratana fangatahana. Ny fanamarinana andrana eto dia tsy mamoaka vola. Aza mandefa tenimiafina, laharan-karatra na phrase de récupération.

Tsy azo avoaka ho fepetra farany ity drafitra ity. Mila fanapahan-kevitry ny tompon’andraikitra momba ny anaran’ny mpivarotra, vidiny sy vola ekena, faharetan’ny fitahirizana, fe-potoana famerenam-bola, fanodinana fangatahana sy fifandraisana amin’ny support. Mila pejy politika voamarina azo jerena sy adiresy fanampiana tena raisina.

## Fanaraha-maso sy famerenana

1. Jereo aloha ny SHA sy ny service kendrena. QA fotsiny. Rehefa vita CI dia deploy ny commit voafidy. Ny GET /healthz dia tokony hamerina check finished amin’ny QA. Aza atao porofon’ny fandoavam-bola ny valin’ny healthz irery.
2. Hamarino ny tondro web_wallet_fixture, mcp_grant_fixture, isolation, tls_role, browser_queue ary restart. Raha checkpoint_saved, manomboha instance vaovao amin’io SHA io ihany ary hamarino restored_and_revoked. Mampiasa olona andrana sy pejy anatiny ny QA.
3. Raha misy tsy fahombiazana, tazomy ho mihidy ny fidirana, ampitahao amin’ny tondro voamarina teo aloha ary avereno amin’ny commit maintso farany ny service voakasika. Aza averina amin’ny kinova mandefa fangatahana direct ny Papi. Atsaharo aloha ny flags de test. Tsy afindra amin’ny tompony ny base QA.
4. Alohan’ny hisokafana, manaova backup voafina sy restauration amin’ny base mitokana, zahao ny isan’ny enregistrements sy ny fanavahana kaonty. Jereo koa ny fahatapahana maharitra, fanandramana kaonty roa, alertes voaray, fisian’ny support ary fahavitan’ny fangatahana famafana. Aza averina amin’ny laoniny ny profil efa nofoanana.

## Fanamarinana tokana

Ampiasao amin’ny tontolo misy Python sy ny dépendances voatondro ny `PYTHONPATH=agent-service python agent-service/ci/preview_gate.py`. Mamaky indray mandeha ny healthz roa ny programa. Tsy manoratra afa-tsy ny ora UTC, ny service ary ny sata. Miverina amin’ny code 1 raha tsy ampy ny porofo na mila fanamarinana. Tsy mandefa hafatra amin’olona izy. Ny mobile_test_ok dia tsy porofon’ny callback tsirairay na ny BRED. Ny dashboard mahazo manolotra BRED raha natokana ho an’izany ny checkout Sandbox sy navela mazava ny hosted_card. Ao amin’ny Papi ihany no azo ampidirana karatra.
