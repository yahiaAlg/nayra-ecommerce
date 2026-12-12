# Déployer NAYRA sur Render (render.com)

Procédure pas à pas, testée en simulation locale (build sans disque, démarrage avec disque, gunicorn, HTTPS derrière proxy, médias, page 403). **Non testée sur un vrai compte Render** : les valeurs marquées ⚠ sont à confirmer dans le tableau de bord au moment du déploiement.

## 1. Ce que vous déployez, et pourquoi ainsi

| Choix | Raison |
|---|---|
| **Service web payant** (`plan: starter`), pas l'offre gratuite | Le disque persistant n'existe que sur un service payant, et l'offre gratuite bloque le SMTP sortant (ports 25, 465, 587) : aucun e-mail client ne partirait. Le port 25 reste bloqué partout ; le projet utilise 465 (SSL), autorisé sur un service payant. |
| **SQLite sur un disque persistant** (`/var/data`) | Aucun changement de code. Le disque est de toute façon indispensable : photos de produits, justificatifs de paiement et photos de retour sont des fichiers envoyés, perdus à chaque déploiement sans disque. La base sur le même disque évite un second service. |
| **Une seule instance, un seul processus gunicorn** (4 threads) | Un disque ne se monte que sur une instance ; SQLite n'a qu'un écrivain ; le compteur anti-abus du « mot de passe oublié » est par processus. |
| Région **Francfort** | La plus proche de l'Algérie parmi les régions de Render ⚠ (vérifier la liste actuelle). |

**Conséquences à accepter** : à chaque déploiement l'ancienne instance s'arrête avant la nouvelle (**quelques secondes d'indisponibilité**, pas de déploiement sans coupure) ; pas de mise à l'échelle horizontale ; les migrations, la graine et les variantes d'image s'exécutent **au démarrage**, car le disque n'est accessible ni au build ni en pre-deploy. Coût : le plus petit service payant (environ 7 $/mois ⚠) + le disque facturé à sa taille ; voir la grille de tarifs de Render.

Fichiers du dépôt concernés : `render.yaml` (Blueprint), `render_build.sh`, `render_start.sh`, `requirements.txt` (gunicorn), réglages `DJANGO_MEDIA_ROOT`, `RENDER_EXTERNAL_HOSTNAME`, `RENDER_EXTERNAL_URL` (`config/settings.py`).

## 2. Avant de commencer

1. Un compte Render et une carte bancaire.
2. Le projet dans un dépôt **GitHub ou GitLab** (privé de préférence). `db.sqlite3`, `media/`, `staticfiles/`, `.env` n'y sont **pas** (`.gitignore` s'en charge).
3. Une boîte e-mail SMTP en SSL port **465**. Pour l'instant, deux boîtes provisoires sur `mail.pihilics-product.com` : `nayra_commercial@pihilics-product.com` (compte d'envoi) et `nayra_admin@pihilics-product.com` (copies internes), même mot de passe. Le mot de passe n'est **jamais** écrit dans un fichier du dépôt : il se saisit dans le tableau de bord Render (`EMAIL_HOST_PASSWORD`). Quand les boîtes `nayra.dz` existeront, changer `EMAIL_HOST`, `EMAIL_HOST_USER`, `ADMIN_NOTIFICATION_EMAIL`, `COMMERCIAL_NOTIFICATION_EMAILS` et le mot de passe.
4. Le nom de domaine `nayra.dz` et l'accès à sa zone DNS (peut venir après le premier déploiement).
5. Un e-mail et un mot de passe **solide** pour le premier administrateur.

## 3. Premier déploiement

1. **Pousser** le code sur la branche `main` du dépôt.
2. Render → **New › Blueprint** → choisir le dépôt → Render lit `render.yaml`.
3. Renseigner les variables demandées (celles marquées `sync: false`) :
   - `EMAIL_HOST_PASSWORD` : le mot de passe des boîtes e-mail (voir § 2). Si l'interface exige une valeur et que vous ne l'avez pas encore, saisissez-en une provisoire et corrigez-la dès que possible : tant qu'elle est fausse, les envois échouent (journalisés) ⚠.
   - `SEED_ADMIN_EMAIL` et `SEED_ADMIN_PASSWORD` : le premier administrateur.
   - `NAYRA_PHOTOS` (= `auto`) et `PEXELS_API_KEY` (optionnelle) : photos de la démonstration, voir § 3 bis.
   - `SEED_DEMO_PASSWORD` : le mot de passe **privé** des comptes de démonstration (voir § 3 bis ; le Blueprint est réglé sur `NAYRA_SEED=full`). Il ne doit pas être `Demo-Nayra-2026`, public dans le dépôt : le démarrage le refuse.
4. Vérifier le résumé (service `nayra`, disque `nayra-data` 5 Go monté sur `/var/data`) puis **Apply**.
5. Suivre les journaux. Un bon déploiement montre : build (`pip install`, `collectstatic`, `check --deploy`), puis au démarrage `Applying … OK`, `Données minimales prêtes.`, `Variantes prêtes…`, `Booting worker`, et le statut **Live**. L'avertissement `nayra.W001` signifie « mot de passe SMTP vide » ; `security.W005` / `W021` sont des engagements HSTS à prendre plus tard : normaux.
5 bis. **Tester l'envoi** : Render › Shell, `python manage.py test_staff_mail` envoie un vrai message aux destinataires internes et affiche le résultat (ou `--to vous@exemple.com`). En cas d'échec de connexion SSL, le certificat de `mail.pihilics-product.com` est peut-être émis pour un autre nom (fréquent en hébergement partagé) : demandez à l'hébergeur le nom exact du serveur de messagerie et mettez-le dans `EMAIL_HOST`.
6. Ouvrir l'adresse `https://nayra-xxxx.onrender.com` : le site répond. Tant que `SITE_URL` n'est pas défini, Render fournit son adresse à NAYRA automatiquement.
7. Se connecter à `/admin/`. Le formulaire d'administration demande le **nom d'utilisateur**, qui est la partie de l'e-mail avant le `@` (ex. `boss` pour `boss@example.com`) ; le mot de passe est celui de l'étape 3.
8. **Supprimer `SEED_ADMIN_PASSWORD`** des variables du service (l'administrateur existe maintenant ; la graine ne le recrée pas et ne change jamais son mot de passe). Render redéploie.
9. Dans l'administration, **Core › Identité de l'entreprise** : numéro RC, NIF / TVA, rue, téléphone. Puis relire les documents légaux (brouillons : « à faire valider », voir le README, section 2e) et créer les comptes Commercial.

## 3 bis. Site de démonstration ou site réel : `NAYRA_SEED`

`render_start.sh` choisit la graine au démarrage selon la variable `NAYRA_SEED` (les deux sont idempotentes : relancer ne duplique rien et n'écrase pas ce que vous avez modifié) :

| `NAYRA_SEED` | Ce qui est semé | Usage |
|---|---|---|
| `minimal` (défaut du script) | 58 wilayas, réglages, textes légaux (CGV, confidentialité), identité « À renseigner », administrateur si `SEED_ADMIN_*` | **site réel** (équivalent de `build.sh` sur un autre serveur) |
| `full` (réglage actuel de `render.yaml`) | tout ce qui précède + 18 pièces, 4 magasins, FAQ, journal, 3 clientes, un compte Commercial, un compte de magasin, un administrateur et des commandes, réservations, avis et messages d'exemple | **démonstration / pré-production** |

- Avec `full`, le script lance `seed_full --force` (la commande refuse sinon hors `DJANGO_DEBUG`, car ses comptes ont un mot de passe connu). Il exige donc `SEED_DEMO_PASSWORD` **privé** et s'arrête (déploiement en échec, ancienne version conservée) s'il est absent ou égal au mot de passe public du dépôt. Les comptes de démonstration se connectent par e-mail (`…demo@example.com`) ; l'administration demande le nom d'utilisateur (`admin_demo`, `commercial_demo`).
- **Photos de la démonstration** (`NAYRA_PHOTOS`, `render.yaml` : `auto`) : au premier semis, les images (produits, vitrine, accueil, journal) sont **téléchargées une fois** puis enregistrées sur le disque ; le navigateur ne les appelle jamais chez le service. `auto` = **Pexels** si `PEXELS_API_KEY` est renseignée (photos de mode choisies par catégorie : robes, sacs, foulards…), sinon **Picsum** (aucune clé, mais photos quelconques, pas de la mode). `pexels` sans clé retombe sur Picsum ; `none` garde les illustrations locales. Clé gratuite : créer un compte sur pexels.com puis la page API. Un service injoignable ou une image illisible retombe sur l'illustration locale pour cette image ; après trois échecs de suite le service est abandonné (le démarrage n'attend pas 15 s par image). Premier démarrage : compter environ une à deux minutes de plus (une soixantaine d'images). Les journaux listent les crédits (photographe et page Pexels) : **Pexels demande de créditer les auteurs et de renvoyer vers pexels.com ⚠ (relire leurs conditions) ; ces photos servent à une démonstration, pas à un site ouvert au public : pour le site réel, importer vos propres photos dans l'administration.**
- Les photos ne sont posées qu'**à la création** des images : une base déjà semée garde ses illustrations (repartir d'un disque vierge, § 3 bis, pour passer aux photos).
- Les données de démonstration (RC, NIF, adresse, téléphone, prix, délais) sont **fictives** : ne jamais ouvrir ce site aux vraies clientes.
- `seed_full` n'envoie aucun e-mail et n'ouvre aucune connexion réseau.
- **Passer de la démonstration au site réel** : la graine `minimal` n'efface rien. Mettre `NAYRA_SEED=minimal`, puis repartir d'un disque vierge : dans le Shell du service, `rm -rf /var/data/db.sqlite3* /var/data/media`, puis *Manual Deploy › Restart* ⚠ (ou supprimer et recréer le disque depuis le tableau de bord). Les sauvegardes de la démonstration ne se mélangent pas à celles du site réel.
- `build.sh` (serveur classique, hors Render) fait toujours `seed_minimal`, jamais `seed_full`.

## 4. Brancher le domaine nayra.dz

1. Render → service → **Settings › Custom Domains** → ajouter `nayra.dz` et `www.nayra.dz`. Render affiche les enregistrements DNS exacts à créer chez votre registraire ⚠ (en général un enregistrement pour le domaine nu et un CNAME pour `www`).
2. Attendre la vérification et le certificat TLS (Render le délivre ; compter de quelques minutes à quelques heures selon la propagation DNS).
3. Définir alors ces variables, puis laisser Render redéployer :
   - `SITE_URL` = `https://nayra.dz` (liens des e-mails, adresse du webhook, protection CSRF) ;
   - `DJANGO_CSRF_TRUSTED_ORIGINS` = `https://nayra.dz,https://www.nayra.dz,https://nayra-xxxx.onrender.com` (par défaut, seule `SITE_URL` est acceptée : l'adresse onrender.com cesserait d'accepter les formulaires).
4. `DJANGO_ALLOWED_HOSTS` contient déjà `nayra.dz,www.nayra.dz` ; l'adresse onrender.com est ajoutée automatiquement (les sondes de santé de Render l'utilisent).
5. Après quelques jours de vérification en HTTPS : `DJANGO_HSTS_SECONDS=31536000` (engagement difficile à retirer ; voir README, Tranche 22).

## 5. Paiement par carte (Chargily), quand vous êtes prêt

Dans les variables du service : `CHARGILY_KEY`, `CHARGILY_SECRET`, `CHARGILY_API_URL` (test : `https://pay.chargily.net/test/api/v2/` avec des clés `test_…` ; réel : `https://pay.chargily.net/api/v2/` avec des clés `live_…` ; ne jamais mélanger : `check --deploy` échoue sinon). Déclarer le webhook `https://nayra.dz/paiements/chargily/webhook/` chez Chargily, puis cocher la case **Core › Réglages de commande › paiement par carte**. Détails : README, Tranche 22.

## 6. Sauvegardes

- Render prend un **instantané automatique du disque toutes les 24 h**, conservé au moins 7 jours ; restaurer un instantané **perd** tout ce qui a été écrit depuis, en bloc.
- Ajoutez **votre propre copie** avant chaque opération risquée et chaque semaine. Dans le **Shell** du service (Render › Shell) :

  ```bash
  mkdir -p /var/data/backups
  python - <<'PY'
  import sqlite3, datetime
  stamp = datetime.date.today().isoformat()
  src = sqlite3.connect("/var/data/db.sqlite3")
  dst = sqlite3.connect(f"/var/data/backups/db-{stamp}.sqlite3")
  src.backup(dst)   # copie cohérente même pendant que le site tourne (ne pas copier le fichier à la main)
  PY
  tar czf /var/data/backups/media-$(date +%F).tgz -C /var/data media
  ```

  Rapatriez ces fichiers **hors de Render** (SSH + `scp`, ou `magic-wormhole`, tous deux documentés par Render ⚠) : une sauvegarde qui reste sur le même disque ne protège pas d'une perte du disque. Nettoyez les anciennes copies : elles occupent le disque de 5 Go.
- Test de restauration : sur votre poste, `DJANGO_DB_PATH=/chemin/db-AAAA-MM-JJ.sqlite3 python manage.py check` puis ouvrir le site en local.

## 7. Mises à jour courantes

- **Déployer** : `git push` sur `main`. Par défaut Render redéploie à chaque commit ; pour garder la main, désactiver le déploiement automatique dans **Settings › Build & Deploy** et utiliser *Manual Deploy* ⚠. Chaque déploiement : build, arrêt de l'ancienne instance, `migrate`, démarrage (quelques secondes à quelques minutes d'indisponibilité si de grosses migrations).
- **Avant un déploiement qui contient une migration** : faire la copie du § 6.
- **Revenir en arrière** : Render › **Rollbacks** redéploie une version précédente du code, mais **ne défait pas les migrations** ni les données. Une migration destructive se corrige en avant, ou par restauration de votre copie du § 6.
- **Changer une variable** : l'enregistrer redéploie le service.
- **Graine** : voir § 3 bis. Sur le site réel, `NAYRA_SEED=minimal` ; ne jamais lancer `seed_full` sur une base qui contient de vraies commandes.
- **Questions d'aide** (FAQ) : `seed_minimal` n'en sème aucune ; saisissez-les dans l'administration à partir de la liste du jeu de démonstration (README, 2e).

## 8. Exploitation

- **Journaux** : Render › Logs (accès gunicorn et erreurs). Les e-mails envoyés sont journalisés (`core.emails`).
- **Espace disque** : Render › Disks ; l'agrandir ne coupe pas le service, le réduire est impossible.
- **Secrets** : `DJANGO_SECRET_KEY` générée par Render. La changer déconnecte tout le monde et invalide les liens « mot de passe oublié » en cours.
- **E-mails** : si rien n'arrive, vérifier `nayra.W001` (mot de passe vide), le port 465, puis les journaux `core.emails`. `NOTIFY_ASYNC=True` rend les envois plus rapides pour la cliente mais peut perdre un message au redémarrage : laissé à `False`.
- **Charge** : 1 processus × 4 threads convient à un petit catalogue. Variables `NAYRA_WORKERS` / `NAYRA_THREADS` pour changer ; au-delà d'un processus, le compteur anti-abus du mot de passe oublié n'est plus partagé (README, Tranche 23) et SQLite supporte mal plusieurs écrivains.

## 8 bis. Fichiers statiques et médias (WhiteNoise)

Déjà configuré, rien à ajouter sur Render : WhiteNoise sert les statiques **et** les médias depuis gunicorn, sans nginx.

- **Statiques** : `collectstatic` (au build) les compresse (`.gz` et `.br`, grâce à `whitenoise[brotli]`) et les renomme avec une empreinte ; ils sont servis avec `Cache-Control: max-age=315360000, public, immutable` et un redéploiement renouvelle le cache tout seul. Les fichiers sans empreinte reçoivent `WHITENOISE_MAX_AGE` (1 h).
- **Médias** (`/media/…`, dossier `DJANGO_MEDIA_ROOT` sur le disque) : cherchés sur le disque à chaque requête, donc une photo envoyée en administration est visible aussitôt ; cache 1 h. Aucun accès hors du dossier (`..`, `%2e%2e` refusés).
- Vérifié en simulation : statique haché servi en `immutable` ; `Accept-Encoding: br` → `br`, `gzip` → `gzip`, sinon fichier brut.

**⚠ À connaître avant la mise en ligne** : tout ce qui est sous `/media/` est servi **sans connexion**, y compris `payment_proofs/<référence>/…` (reçus de virement) et `return_photos/<référence>/…`. Les références sont séquentielles ; un fichier est donc accessible à quiconque devine l'adresse. Voir la question posée dans le README (2e, « Fichiers privés »).

## 9. Dépannage

| Symptôme | Cause probable | Que faire |
|---|---|---|
| Build : `DJANGO_DEBUG=False exige une vraie DJANGO_SECRET_KEY` | variable absente ou vide | la recréer (`generateValue`) |
| Build : `nayra.E001` | clés Chargily et URL de deux environnements différents | les aligner (§ 5) |
| Démarrage : `DJANGO_DB_PATH doit pointer…` | variable absente | `/var/data/db.sqlite3` et `/var/data/media` |
| Déploiement qui ne passe jamais *Live* | port non ouvert (échec de `migrate`) | lire les journaux de démarrage ; corriger ; la version précédente ne revient pas toute seule, utiliser Rollbacks |
| 400 *Bad Request* | hôte absent de `DJANGO_ALLOWED_HOSTS` | ajouter le domaine |
| 403 sur chaque formulaire (CSRF) | origine absente de `DJANGO_CSRF_TRUSTED_ORIGINS` / `SITE_URL` incorrect | § 4, étape 3 |
| Redirection en boucle | `DJANGO_BEHIND_PROXY` absent ou faux | `True` (déjà dans `render.yaml`) |
| Photos et justificatifs disparus après un déploiement | médias hors du disque | `DJANGO_MEDIA_ROOT=/var/data/media`, disque monté |
| Aucun e-mail | offre gratuite (SMTP bloqué), mot de passe vide ou faux, port 25 | service payant, port 465 |
| Page 404 sur une image récente | fichier envoyé hors de `MEDIA_ROOT` | vérifier `DJANGO_MEDIA_ROOT` |

## 10. Plus tard, si le site grandit

- **PostgreSQL géré par Render** : demande un changement de code (le projet ne gère aujourd'hui que SQLite et MySQL/MariaDB) et une migration des données.
- **Fichiers envoyés sur un stockage objet** (type S3) : supprime la dépendance au disque, permet plusieurs instances et des déploiements sans coupure ; demande aussi un changement de code (stockage par défaut et service des médias).
- Ces deux changements ensemble permettent de supprimer le disque et de monter à plusieurs instances.

## 11. Liste de mise en ligne

- [ ] Service payant, disque monté sur `/var/data`, région choisie
- [ ] `NAYRA_SEED=minimal` pour le site réel (`full` seulement pour la démonstration, avec un `SEED_DEMO_PASSWORD` privé)
- [ ] Premier déploiement *Live*, `/` et `/admin/` répondent en HTTPS
- [ ] `SEED_ADMIN_PASSWORD` supprimé des variables
- [ ] Identité de l'entreprise renseignée (RC, NIF / TVA, rue, téléphone)
- [ ] Mot de passe SMTP correct ; une commande de test envoie bien ses e-mails
- [ ] Domaine branché, `SITE_URL` et `DJANGO_CSRF_TRUSTED_ORIGINS` à jour
- [ ] Textes légaux relus par un juriste (README, 2e) ; mention « à faire valider » retirée
- [ ] Première sauvegarde manuelle rapatriée hors de Render, restauration testée
- [ ] Chargily : clés réelles, webhook déclaré, case cochée (si carte au lancement)
- [ ] HSTS monté à 1 an après vérification
