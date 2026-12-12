# NAYRA — Backend (gabarits de pages en cours)

Miroir du backend Django « bike » (10 apps) pour la mode féminine algérienne.
Cette archive contient les modèles (étape 1), les signaux, la couche d'e-mails et les notifications (étape 2) **et** les utils de chaque app (étape 3).

Ordre des étapes : modèles → signaux → **utils** (ici) → formulaires → urls → vues.

## Lancer

```bash
pip install -r requirements.txt
python manage.py migrate
python verify_models.py        # 81 vérifications, transaction annulée à la fin
python verify_signals.py       # 95 vérifications, base de test éphémère (vrais commits)
python verify_utils.py         # 115 vérifications, base de test éphémère (vrais commits)
```

## Applications

| App | Modèles |
|---|---|
| `core` | `Wilaya`, `Language`, `CheckoutSettings`, `CompanyInfo`, `VATRate`, `ShippingZone` (+ `constants.py`, cache des listes de choix) |
| `accounts` | `UserProfile` (rôle `store_staff`, FK `store`), `Address`, `WardrobeEntry` (code pièce) |
| `catalog` | `Category`, `Product`, `ProductColor`, `ProductSize`, `OptionGroup`, `Option`, `ProductImage`, `ProductSpec`, `RelatedProduct`, `RecommendedAccessory`, `Review`, `Favorites`/`FavoriteItem`, `Compare`/`CompareItem` |
| `cart` | `Cart`, `CartItem` (`selected_options`), `PromoCode` |
| `orders` | `Order` (`NAY-AAAA-NNNN`), `OrderItem`, `ShipmentEvent` (6 étapes), `PaymentProof` |
| `bookings` | `TimeSlot`, `AlterationTier`, `FittingBooking`, `AlterationBooking` |
| `stores` | `Store` |
| `programs` | `InstallmentPlan`, `ProtectionTier` |
| `content` | `FAQEntry`, `Story`, pages Accueil / À propos / Support / 404 (+ lignes répétables), `LegalDocument` |
| `support` | `ContactMessage` |

## Correspondance avec la base « bike »

| Bike | NAYRA |
|---|---|
| `dealers.Dealer` | `stores.Store` |
| `GarageEntry.vin` / `service_due_at` | `WardrobeEntry.piece_code` / `care_due_at` |
| `VariantGroup` / `VariantOption` | `OptionGroup` / `Option` |
| `RecommendedAccessory.motorcycle` | `RecommendedAccessory.clothing` |
| `Wishlist` / `WishlistItem` | `Favorites` / `FavoriteItem` |
| `TestRideBooking` (licence, décharge) | `FittingBooking` (`usual_size`, `terms_acknowledged`) |
| `ServiceBooking` / `ServiceTier` | `AlterationBooking` / `AlterationTier` (hem, fit, full) |
| `FinancingPlan` / `InsuranceTier` | `InstallmentPlan` / `ProtectionTier` (`price` unique, plus de prix mensuel) |
| `CartItem.selected_upgrades` | `CartItem.selected_options` (clé `option_group`) |
| `Order.financing_plan` / `insurance_tier` | `Order.installment_plan` / `protection_tier` |
| Étape d'expédition `manufacturing` | `preparation` |
| Référence `PHL-…` | `NAY-…` |

## Écarts voulus par rapport à la base « bike »

- `ProductSize` accepté sur vêtements **et** chaussures (BR-CAT-05) : le bike le réservait aux accessoires.
- `ProductType` = `clothing` / `accessory` ; `is_clothing` remplace `is_motorcycle`.
- Seuil de livraison gratuite par défaut : **15 000 DA** (150 000 DA dans le bike, calibré motos).
- Libellés, `verbose_name`, messages, valeurs par défaut des pages : **français**.
- `SupportPageContent` : champ de chat en direct supprimé (hors périmètre).
- `constants.py` : alias de compatibilité et alias « figés » de migration supprimés (projet neuf, sans historique).
- `AlterationTier` n'a pas de champ d'intervalle : la règle « Entretien conseillé » (12 / 12 / 24 mois) vivra dans `bookings.utils` (étape utils).

## Volontairement absents de cette étape

Formulaires, urls, vues, admin, gabarits d'e-mail, commandes de seed, appels Chargily (tout cela est fait depuis : voir les étapes 3 à 10 ci-dessous).

## Étape 2 — ce qui a été ajouté

| Fichier | Rôle |
|---|---|
| `core/emails.py` | Envoi habillé, routage admin + Commercial, `send_after_commit`, `run_in_background` |
| `core/notifications.py` | Alertes internes : cliente inscrite / modifiée, panier, favoris, avis, action d'un Commercial (appelées par les vues) |
| `core/signals.py` | Invalidation du cache des choix (wilayas, langues, créneaux) |
| `accounts/signals.py` | `UserProfile` créé avec l'utilisateur |
| `catalog/signals.py` | Fusion favoris + comparaison à la connexion (plafond 4), note en cache, « achat vérifié » côté serveur |
| `cart/signals.py` | Fusion du panier invité à la connexion |
| `orders/signals.py` | Stock, garde-robe, six étapes de suivi, `payment_state`, justificatifs, e-mails |
| `orders/notifications.py` | Reçu, statut, suivi, instructions de virement, justificatif reçu / confirmé / refusé, carte non aboutie |
| `orders/apps.py` | Groupe « Commercial » créé au `migrate` (permissions limitées) |
| `bookings/signals.py` + `notifications.py` | Entretien de la garde-robe à la fin d'une retouche ; e-mails de réservation |
| `support/signals.py` + `notifications.py` | Accusé + alerte à chaque message de contact |
| `accounts/utils.py`, `bookings/utils.py` | Partiels à l'étape 2 (code pièce ; date d'entretien) — complétés à l'étape 3 |

Changements hors signaux : `COMPARE_LIMIT = 4` dans `catalog/models.py` ; `SELLER_*` renommés `COMMERCIAL_*` dans `config/settings.py` ; `verify_models.py` adapté (profil et suivi sont désormais créés par signaux).

## Règles de conception des signaux

- **Après commit, jamais avant.** Tout e-mail passe par `send_after_commit` : une transaction annulée n'envoie rien, et les lignes d'une commande existent au rendu du reçu. `NOTIFY_ASYNC` (défaut : off) déplace l'envoi hors du fil de la requête.
- **Enregistrement partiel respecté.** Un récepteur ne réagit à `status` / `payment_state` que s'il est dans `update_fields` (ou s'il n'y en a pas) : pas d'e-mail de statut parasite après une décision de paiement, même avec une instance périmée (P13).
- **Stock restauré une seule fois**, gardé par `cancelled_at`, même si la commande est rouverte puis ré-annulée à la main.
- **`payment_state` dérivé à la création seulement** (BR-PAY-01) ; un `FAILED` / `CANCELED` / `EXPIRED` tardif après `CONFIRMED` n'envoie rien.
- **Justificatifs : boîte admin seule**, pas les boîtes Commercial (données financières personnelles).
- **Réservations : la boîte du magasin** s'ajoute aux destinataires de l'alerte quand elle est renseignée.
- **Piège P2** : les récepteurs de fusion lisent `request._pre_login_session_key` (la vue de connexion devra la poser avant `login()`).

## Ce qui reste volontairement hors signaux

- Le suivi qui pilote le statut (statut = dernière étape atteinte), l'e-mail « mise à jour de l'expédition » et les alertes Commercial → admin : faits à l'étape 7 (admin).
- Les alertes avis / favoris / panier / inscription : appelées depuis les **vues** (elles ont besoin de la requête et du diff avant / après).
- Les gabarits d'e-mail : voir `EMAILS.md`.

## Étape 3 — utils

Une `utils.py` par app (sauf `support`, sans logique métier). Les règles vivent ici, une seule fois : les formulaires et les vues les appellent, ils ne les réécrivent pas.

| Module | Contenu |
|---|---|
| `core/utils.py` | TVA par wilaya ; **frais de livraison** (domicile, express = domicile + supplément, retrait en agence = `desk_fee`) ; `get_delivery_options` (tarif affiché = tarif facturé) ; délai « Estimée à la confirmation » ; `validate_postal_code` (règle unique BR-CHK-07 / BR-ACC-05) |
| `accounts/utils.py` | Code pièce ; `password_criteria` / `validate_password_strength` (tous les critères manquants d'un coup) ; `authenticate_by_email` (**P6**) ; nom d'utilisateur généré ; nom complet scindé |
| `cart/utils.py` | `get_cart` ; `build_selected_options` (défaut par groupe, un choix par groupe, options étrangères ignorées) ; `add_item_to_cart` (identité de ligne) ; promo en session, abandonnée si désactivée **ou expirée** |
| `catalog/utils.py` | Filtres et tris boutique / accessoires (longueur lue dans « Longueur (cm) ») ; recherche + suggestions (8) ; « Vous aimerez aussi » ; accessoires recommandés ; `compute_look_total` ; répartition des notes ; récemment consultés (8) ; favoris / comparaison compte ou session ; `add_to_compare` (vêtements, plafond 4) ; bloqueurs de publication |
| `orders/utils.py` | Prix (une seule formule) ; `get_cart_summary` (livraison inconnue tant qu'aucune wilaya) ; revalidation BR-CHK-01 ; `create_order_from_cart` ; accès invitée aux commandes (`grant_guest_order_access`, `can_access_order`) |
| `bookings/utils.py` | Intervalles d'entretien ; `check_slot_conflict` ; `earliest_booking_date` ; accès aux confirmations (**P7**) ; `can_staff_manage_booking` (personnel = son magasin seulement) |
| `stores/utils.py` (nouveau) | Recherche (nom, ville, adresse, wilaya par nom ou numéro) ; position des repères recalée sur l'Algérie ; lien d'itinéraire ; données de l'annuaire |
| `programs/utils.py` | Calculette de paiement échelonné ; « 0 % » tiré du vrai taux ; données JSON pour la page |
| `content/utils.py` | `safe_format` ; `{store_count}` ; champs de fusion de l'entreprise |

Écarts corrigés par rapport au bike :

- **Retrait en agence** : le tarif affiché est désormais le tarif facturé (section 17, écart n° 1).
- **Tri « Nouveautés »** : l'ordre `-created_at` est posé explicitement. Depuis Django 3.1 le `Meta.ordering` est ignoré quand la requête a une annotation d'agrégat ; le bike perdait donc son tri par défaut sur la boutique.
- **Repères de carte** recalés sur l'Algérie (section 17, écart n° 2).
- **Promo expirée** abandonnée en session, pas seulement la promo désactivée (spéc. 15.1).

Hors étape 3 : validation des formulaires, vues, URLs, admin (statut piloté par le suivi), Chargily, statistiques.

## Étape 4 — formulaires

Un `forms.py` par app (patché depuis le bike), plus `core/forms.py` pour ce que tous partagent. Les règles restent dans les `utils` : un formulaire les appelle, il ne les réécrit pas. Tous les libellés et messages sont en français, chaque message est une phrase complète (jamais « Select a valid choice »).

| Module | Contenu |
|---|---|
| `core/forms.py` (nouveau) | `StyledFormMixin` (classes `.form-control` / `.form-select` / `.is-invalid`, téléphone `type=tel`) ; `flatten_errors` (toasts, **P4**) ; `SkipDuplicateModelErrorsMixin` (le `clean()` du modèle ne répète pas une erreur déjà levée) ; `wilaya_field` (« 16 – Alger », relue à chaque rendu) ; `user_contact_initial` |
| `accounts/forms.py` | `RegisterForm` (nom complet, nom d'utilisateur généré, « nouveautés » décoché) ; `LoginForm` (**P6**, un seul message générique) ; `ProfileForm` ; `PreferencesForm` ; `AddressForm` (`validate_postal_code`) |
| `cart/forms.py` | `AddToCartForm` (options via `build_selected_options`, **P1**) ; `CartItemUpdateForm` ; `PromoCodeForm` |
| `catalog/forms.py` | `ClothingFilterForm` / `AccessoryFilterForm` (`filter_kwargs()` → `filter_and_sort_products`) ; `SearchForm` ; `ReviewForm` (`for_customer` : un avis par cliente) |
| `orders/forms.py` | `CheckoutInformationForm` / `CheckoutDeliveryForm` / `CheckoutPaymentForm` (`payment_options` pour le gabarit) ; `GuestOrderLookupForm` ; `OrderStatusFilterForm` ; `PaymentProofForm` |
| `bookings/forms.py` | `FittingBookingForm` ; `AlterationBookingForm` ; `owned_wardrobe_entries` |
| `programs/forms.py` | `InstallmentCalculatorForm` (`calculate()` = formule des utils) |
| `stores/forms.py`, `content/forms.py` | `StoreSearchForm`, `FAQSearchForm` (`query()`) |
| `support/forms.py` | `ContactForm` (service en champ caché) ; `HelpContactForm` (sans service, toujours « Support », **P11**) |

Écarts corrigés par rapport au bike :

- **Taille** : exigée dès que la pièce en propose, vêtement ou accessoire (BR-CAT-05) ; le bike la réservait aux accessoires.
- **Options** : un groupe sans choix reçoit son option par défaut (6.3), au lieu de partir sans option.
- **Filtres** : une chaîne de requête bricolée (`?max_price=abc`) ne produit plus d'erreur ; le champ invalide est ignoré.
- **Modes de paiement** : BaridiMob est retirée des choix tant qu'aucun RIP / CCP n'est renseigné, la carte est refusée côté serveur avec la raison (15.1), pas « choix invalide ».
- **Plan échelonné** : masqué et ignoré quand les cartes sont coupées ; erreur avec un mode non carte.
- **Retouche** : la pièce est déduite de l'entrée de garde-robe (jamais lue de la requête) ; une invitée qui poste une entrée reçoit « Connectez-vous… ».
- **Justificatif** : le type de contenu est contrôlé sur le fichier reçu. Via un ModelForm, Django enveloppe le téléversement dans un `FieldFile` avant la validation du modèle, qui perd `content_type` : sans ce contrôle, seuls l'extension et la taille étaient vérifiées (spéc. 15.2 exige les deux).
- **Dates de réservation** : erreur affichée une seule fois, et attribut `min` = demain sur le champ.
- `Review.clean()` tolère une note absente (le champ est déjà refusé en amont).

Hors étape 4 : urls, vues (pose de `user`, `author_name`, PRG, toasts), admin, Chargily, statistiques, gabarits d'e-mail.

## Étape 5 — urls et vues (TERMINÉE)

État : `urls.py` de chaque app, `config/urls.py` (médias en DEBUG, `handler404`) et **toutes les vues** sont écrits. Il ne reste aucune
vue factice : `python verify_urls.py --final` le contrôle.

| App | urls | vues |
|---|---|---|
| `orders` | ✅ | ✅ (tunnel en 4 étapes, confirmation, suivi, facture, retrouver ma commande, paiement, justificatif, carte) |
| `accounts` | ✅ | ✅ (inscription, connexion, compte à six onglets, profil, préférences, adresses) |
| `cart` | ✅ | ✅ (panier, ajout, stepper et retrait en JSON, code promo, vider) |
| `catalog` | ✅ | ✅ (boutique, accessoires, fiche, avis, composer ma tenue, comparer, favoris, recherche) |
| `bookings` | ✅ | ✅ (essayage, retouches, deux confirmations, file du magasin, changement de statut) |
| `programs` | ✅ | ✅ (paiement échelonné + calcul JSON, protection) |
| `stores` | ✅ | ✅ (annuaire, recherche, repères de carte) |
| `support` | ✅ | ✅ (contact à onglets de service) |
| `content` | ✅ | ✅ (accueil, à propos, journal, centre d'aide + recherche JSON, CGV, confidentialité, 404) |
| `core` | — | ✅ `context_processors.py` (en-tête, menu, navigation active), `core/http.py` (`is_ajax`, `safe_next_url`) |

### Chemins (spéc. 2.3), espaces de noms = noms d'app, montés à la racine

`/boutique/`, `/accessoires/`, `/produits/<slug>/`, `/recherche/`, `/composer-ma-tenue/[<slug>/]` (+ `total/` littéral **avant** le slug),
`/comparer/`, `/favoris/`, `/panier/`, `/commande/{coordonnees,livraison,paiement,verification}/`, `/commandes/`, `/commandes/suivi/`,
`/commandes/<ref>/{confirmation,suivi,facture,paiement}/`, `/connexion/`, `/inscription/`, `/compte/`, `/magasins/`,
`/reservations/{essayage,retouches,file-magasin}/`, `/paiement-echelonne/`, `/protection/`, `/aide/`, `/contact/`, `/journal/`,
`/a-propos/`, `/conditions-generales/`, `/confidentialite/`. Pas de route « retirer le code promo » (6.8). Le webhook Chargily est `/paiements/chargily/webhook/` (étape 6).

### `orders.views` — ce qui compte

- Tunnel : une page par étape, étape suivante verrouillée tant que la précédente n'est pas complète, invitée autorisée, pré-remplissage
  (profil, adresse par défaut). La session ne garde que du JSON (identifiants, chaînes).
- **Vérification** fige les prix et quantités affichés ; **Valider** les rejoue (`create_order_from_cart(expected_prices=…)`). Le bike
  recalculait la table au moment du POST : il ne détectait jamais un changement de prix. Une quantité modifiée après l'affichage renvoie à
  Vérification ; un problème de ligne ne crée rien, chaque ligne est expliquée en toast, retour au panier.
- Les trois formulaires sont **rejoués** sur la session avant la commande (wilaya retirée, carte coupée entre-temps).
- Une transaction, panier vidé, promo effacée, `grant_guest_order_access`, PRG vers la confirmation ; revisiter le tunnel renvoie au panier vide.
- Frais de livraison : `core.utils.get_delivery_options_by_wilaya` (2 requêtes) alimente la page Livraison ; chaque tarif vient de
  `get_shipping_cost` → tarif affiché = tarif facturé (P15) sans AJAX (réservé à quatre usages).
- Pages d'une commande : propriétaire ou session qui l'a passée / retrouvée ; sinon redirection vers « Retrouver ma commande », **y compris
  pour une référence inexistante** (aucune fuite des références).
- Paiement : `orders/payments.py::start_card_payment(order)` est le **seul** point d'appel carte (branché à l'étape 6). Si la passerelle est
  injoignable, la commande est gardée et la page de paiement propose « Réessayer ». `?retour=succes|echec` n'affiche qu'une bannière :
  l'état reste `pending` (P12).

### Corrections hors vues faites au passage

- `CompanyInfo.get_solo()` / `CheckoutSettings.get_solo()` / singletons `content` : à la **première** création, les défauts flottants (`19.00`)
  restaient `float` en mémoire → `Decimal × float` levait `TypeError` dans `get_cart_summary`. Rechargement après création.
- `orders.utils.grant_guest_order_access` / `can_access_order` : une cliente **connectée** qui retrouve une ancienne commande d'invitée par
  référence + e-mail y accède (sinon redirection en boucle vers la recherche). Un propriétaire n'a pas besoin de l'entrée de session.
- `core.utils.get_shipping_cost(zone=, settings_row=)` : paramètres facultatifs pour chiffrer toutes les wilayas sans requêtes en cascade.

### `accounts`, `cart`, `catalog` — ce qui compte

- **Connexion / inscription** : `_pre_login_session_key` posé avant `login()` dans les deux vues (P2 : panier, favoris et comparaison d'invitée
  survivent à la rotation de clé) ; un seul message pour de mauvais identifiants ; sans « Rester connecté », la session expire à la fermeture
  du navigateur. `next` n'est suivi que s'il reste sur le site (le bike redirigeait n'importe où). Déconnexion : POST seulement.
- **Compte** : actions en POST seulement, chaque erreur de formulaire devient un toast (P4), les changements sont lus **avant** `save()` pour
  l'alerte « Cliente modifiée » ; une adresse d'une autre cliente est un 404.
- **Panier** : totaux = `orders.utils.get_cart_summary` (une seule formule, TVA comprise ; livraison `null` tant qu'aucune wilaya n'est choisie) ;
  JSON en chaînes ; le titre compte les lignes, `cart_count` les unités (badge) ; pas de route « retirer le code promo », le code est oublié quand
  le panier devient vide ; couleur manquante = toast (P4) ; option payante dans le prix (P1).
- **Catalogue** : filtres via `ClothingFilterForm.from_query` (sans paramètre : lié aux défauts) ; **les deux cases de disponibilité cochées, ou
  aucune, ne filtrent rien** (la pièce épuisée reste visible, 5.5) ; total « Composer ma tenue » = `compute_look_total`, égal au sous-total du
  panier pour la même sélection ; `composer-ma-tenue/total/` répond en JSON (P3) ; comparer plafonné à 4 vêtements ; « Déplacer vers le
  panier » repasse par `AddToCartForm` (stock et choix obligatoires) et une pièce refusée reste dans les favoris ; une alerte par événement (P13) ;
  avis : compte requis, modifier plutôt qu'empiler, supprimer le sien, publié sous « Prénom N. ».

### `bookings`, `programs`, `stores`, `support`, `content` — ce qui compte

- **Confirmations de réservation (P7)** : propriétaire connectée, session qui l'a créée, ou personnel **de ce magasin** (l'administrateur aussi) ;
  tout le reste — invitée, autre cliente, personnel d'un autre magasin, groupe Commercial — reçoit **403**, jamais une redirection. Identifiant
  inexistant : 404. `grant_booking_access` après création, PRG vers la confirmation, toast.
- **Pastilles (P8)** : `bookings.utils.BOOKING_STATUS_BADGE_CLASSES` (demandé → `processing`, confirmé → `shipped`, terminé → `delivered`,
  annulé → `cancelled`), un dictionnaire explicite ; l'état sans entrée lève une `KeyError` au lieu d'être deviné. Chaque réservation de la
  confirmation et de la file porte `badge_class`.
- **Prix affiché = prix facturé (P15)** : les cartes de formule affichent le prix de la ligne `AlterationTier` réservée (la confirmation relit la
  même ligne : `tier_price`) ; l'essayage expose `piece_prices`, lu sur le queryset du champ (vêtements actifs seulement).
- **Retouches** : l'entrée de garde-robe doit appartenir à la cliente ; la pièce est déduite de l'entrée (jamais celle postée) ; une invitée qui en
  poste une reçoit « Connectez-vous… ». Pré-sélections par la chaîne de requête : `?piece=<slug>` (essayage, retouches) et
  `?garde-robe=<id>` (retouches ; ignoré pour une invitée ou pour l'entrée d'une autre cliente).
- **File du magasin (6.21)** : anonyme → connexion avec retour, cliente / Commercial / personnel sans magasin → 403, personnel → **son** magasin,
  administrateur → tous. Réservation d'un autre magasin : 404 et inchangée. Actions selon l'état (`BOOKING_TRANSITIONS` : demandé → confirmer /
  annuler, confirmé → terminer / annuler, terminé et annulé définitifs). Un créneau déjà confirmé ailleurs donne un message, pas un 500
  (contrainte unique interceptée). La vue n'envoie aucun e-mail : un seul, par le signal (P13).
- **Paiement échelonné** : la calculette du navigateur, le repli `?product=&down_payment=&term_months=` et le JSON appellent la même formule
  (`InstallmentCalculatorForm.calculate`) ; le taux affiché (`apr_label`) est celui du plan. Aucun plan ne modifie un total.
- **Protection** : phrase sous le prix par dictionnaire explicite (`PROTECTION_TIER_SUMMARIES`) ; aucun texte ne promet une prestation absente de `features`.
- **Magasins** : formulaire GET toujours lié ; le total de la carte ne dépend pas de la recherche ; repères dans le cadre Algérie (P16).
- **Contact / centre d'aide** : un seul enregistrement (`support.views.save_contact_message`), `message.user` posé, PRG + toast, une erreur =
  un toast (P4). Le formulaire embarqué est `HelpContactForm` : classé « Support » (P11).
- **Centre d'aide** : `content.utils.search_faq` est l'unique correspondance de la page (`?q=`) et du JSON (`aide/recherche/`) : leurs sections
  sont identiques (testé sur 11 requêtes). La catégorie se cherche par son **libellé français** (« Retouches »), pas par son code technique
  (le bike comparait le code). Compte des tuiles : total, indépendant de la recherche.
- **Accueil / à propos** : textes éditables, chiffres calculés (nombre de magasins, de pièces, vêtement vedette = le plus cher **actif**) ;
  « {store_count} » fusionné ; une accolade égarée dans un texte éditable n'est jamais un 500 (`safe_format`). Témoignages = avis approuvés à
  cinq étoiles. Journal : le plus récent en vedette, sans doublon dans la grille ; le corps reste du texte brut (échappé par le gabarit).
- **404** : `page_not_found_view` ne dépend pas de la base — si la lecture du texte échoue, les valeurs par défaut servent, jamais un 500.

### Décisions prises dans ce lot

- **Précommande à stock 0 : vendable.** `Product.availability_status` teste désormais le drapeau avant le stock (le panier et la commande
  l'acceptaient déjà ; seul l'affichage la déclarait « Épuisé » et la cachait du filtre « Précommande »).
- **Disponibilité** : deux cases cochées ou aucune = pas de filtre (`ClothingFilterForm.filter_kwargs`).
- À trancher : annuler une commande restitue le stock complet, y compris pour une précommande vendue à stock 0 (le stock peut donc dépasser
  la réalité) ; voir `orders/signals.py`.

### Ajouts hors vues

`core/http.py` ; `catalog.utils.review_author_name` ; `cart.utils.default_color_and_size` ; `FilterForm.from_query` ;
`bookings.utils` : `BOOKING_STATUS_BADGE_CLASSES`, `booking_status_badge_class`, `BOOKING_TRANSITIONS`, `available_booking_actions`,
`can_transition`, `booking_queue_scope` ; `content.utils` : `search_faq`, `group_faq`, `faq_category_tiles`, `FAQ_CATEGORY_ICONS`.

### À trancher (non bloquant)

- **File du magasin : actifs seulement.** La file montre les réservations demandées et confirmées (design system 5.21 : « nothing is pending »
  → état vide) ; une réservation terminée ou annulée en sort. La spéc. 6.21 dit « liste les essayages et retouches » sans préciser : à confirmer.
- **Prix d'une retouche non figé.** `AlterationBooking` n'enregistre pas le prix de la formule : la confirmation relit le prix **actuel** de la
  ligne. Si le tarif change entre la demande et la consultation, la page change. Un champ `price_at_booking` règlerait la question.
- **Confirmation vue par l'administrateur** : comme le personnel de magasin, l'administrateur lit toute confirmation (matrice des droits : « file
  ✅ tous »). Le groupe Commercial n'a pas la file et reçoit donc 403.
- **P9 (commentaires de gabarit)** : non testable sans gabarits ; à vérifier à l'étape des gabarits (commentaires en bloc seulement).

### Vérifications de cette étape

```bash
python verify_urls.py --final         # routes, littérales avant dynamiques, chemins français, noms des notifications, aucune vue factice
python verify_views.py [section]      # sections : orders, accounts, cart, catalog, bookings, programs, stores, support, content ;
                                      # client de test + chargeur de gabarits factice (codes, redirections, contexte, JSON, session)
```


## Étape 6 — Chargily Pay (paiement CIB / Edahabia)

Fichiers : `orders/chargily.py` (appel sortant, signature, règlement par événement), `orders/payments.py` (`start_card_payment`),
`orders/views.py::chargily_webhook_view`, route `orders:chargily_webhook` = `/paiements/chargily/webhook/`.

### Configuration (`.env`)

| Variable | Rôle |
|---|---|
| `CHARGILY_SECRET` | jeton de l'appel sortant **et** clé de signature du webhook (jamais dans git) |
| `CHARGILY_KEY` | clé publique, non utilisée côté serveur |
| `CHARGILY_API_URL` | **test** par défaut (`…/test/api/v2/`) ; la production est un autre couple URL + clés |
| `CHARGILY_TIMEOUT` | délai maximal de l'appel sortant, 10 s par défaut |
| `SITE_URL` | base des URL de retour et du webhook envoyées à Chargily |

La route carte reste coupée tant que « paiement par carte activé » est décoché (réglages de commande, BR-PAY-02). Dans le tableau de bord
Chargily : enregistrer l'URL du webhook ; désactiver `chargily_app` pour ne garder que CIB et Edahabia. Le SDK `chargily-pay` n'est plus
une dépendance (il n'avait aucun délai maximal) ; `requests` l'est.

### Ce qui compte

- **Création** : `start_card_payment(order)` verrouille la commande, **reprend** un paiement vivant (même lien, aucun appel) ou en crée un
  nouveau si `can_retry_card_payment` ; deux clics simultanés ne font pas deux paiements. Toute panne (clé absente, réseau, délai, refus HTTP,
  réponse sans lien) → `CardPaymentError`, la commande est gardée, « Réessayer » s'affiche. Montant = total arrondi au dinar (x,50 → supérieur).
- **Webhook** : POST seulement, `csrf_exempt`, signature HMAC-SHA256 du **corps brut** (403 sinon, sans rien lire ; sans secret configuré, jamais
  accepté), 400 si le corps signé est illisible, puis **toujours 200** (commande inconnue, événement non géré, rejeu).
- **Règlement** (`process_webhook_event`, une écriture sous verrou, donc un seul e-mail par événement — P13) :
  - `paid` → confirmé ; `failed` / `canceled` / `expired` → états du même nom, réessai rouvert ;
  - rejeu : aucune écriture, aucun e-mail ;
  - **confirmé est final** : un échec tardif ou rejoué ne le rétrograde jamais ;
  - un échec ne vise que le paiement **courant** : l'événement d'un ancien lien (remplacé par « Réessayer ») est ignoré ;
  - un `paid` d'un ancien lien est retrouvé par la référence placée dans les métadonnées signées : l'argent reçu n'est pas perdu ;
  - un `paid` dont le montant ne correspond pas au total n'est **pas** confirmé (erreur journalisée) ;
  - une commande par virement n'est jamais réglée par ce webhook.
- Retour du navigateur (`?retour=succes|echec`) : bannière seulement (P12).

### Écarts corrigés par rapport au bike
Pas de délai maximal sur l'appel sortant ; un événement tardif écrasait un paiement confirmé ; un échec d'un ancien paiement cassait le
paiement en cours ; aucun contrôle du montant ; URL du webhook écrite en dur ; textes et URL de retour en anglais (`?from=chargily_…`).

### À trancher / à surveiller
- **Commande annulée puis payée** : l'état passe à « confirmé » (l'argent est réel), l'erreur est journalisée, mais le **remboursement est
  manuel** et l'e-mail « Paiement confirmé » part quand même. À traiter par une règle métier (alerte admin ?).
- **Relance** : l'hypothèse « Chargily relance sur tout code non 2xx » vient du bike, non vérifiée ici ; elle ne sert qu'aux 403 / 400.
- **Test réel** : rien n'a été joué contre le bac à sable Chargily (le réseau n'y est pas) ; à faire avec de vraies clés de test avant mise en ligne.
- Format du payload (`data.id`, `data.amount`, `data.metadata`) pris sur la documentation du bike et du SDK : à confirmer sur un événement réel.

### Vérification
`python verify_views.py chargily` (51 vérifications : création, reprise, pannes, signature, rejeu, ancien paiement, montant, virement).


## Étape 7 — Administration

Fichiers : `<app>/admin.py` pour les dix apps, `catalog/resources.py` (import / export), `orders/utils.py` (règles du suivi),
`orders/templates/admin/orders/paymentproof/reject_proofs.html` (seul gabarit de cette étape : le motif d'un refus en lot).
En-têtes : « NAYRA — Administration », « Gestion de la boutique ». Tout est en français (P17, testé sur les libellés écrits à la main).

### Rôles
| | Administrateur | Commercial (groupe) |
|---|---|---|
| Commandes | tout, suppression comprise | voit, change le **statut**, édite le **suivi**, annule ; ne supprime jamais |
| Champs de passerelle (identifiants Chargily) | vus | **masqués** |
| Justificatifs de paiement | vérifie (un par un ou en lot) | aucun accès (403, bloc absent de la commande) |
| Réservations | tout | confirme / termine / annule |
| Paniers, favoris, avis | lecture | lecture |
Le groupe est créé à `migrate` avec ces seuls droits ; l'administration est alertée de ce que change un Commercial.

### Commandes (spéc. 6.22)
- Une commande ne s'ajoute pas ; seul le **statut** s'édite (montants, référence, état du paiement : jamais). Le statut d'une commande **annulée** n'est plus
  modifiable (la remettre « en traitement » ne redécrémenterait pas le stock).
- **Suivi** : les six étapes semées, qu'on coche / date / annote (transporteur, numéro, note) ; ni ajout ni suppression. Cochée sans date → datée
  maintenant ; décochée → sa date part (sauf date modifiée dans le même envoi). Le **statut suit l'étape atteinte la plus récente**, dans les deux sens,
  sauf statut choisi à la main dans le même envoi ; une commande annulée n'est jamais ressuscitée. Règles pures dans `orders.utils`
  (`stamp_ticked_stages`, `sync_status_with_tracking`, `tracking_change_lines`).
- **Un seul e-mail à la cliente** par enregistrement : l'e-mail de statut porte les lignes « ancien → nouveau » du suivi ; sans changement de statut,
  un e-mail « Mise à jour de l'expédition ». Rien n'est envoyé si rien n'a changé.
- **Un seul e-mail d'alerte** à l'administration par enregistrement d'un Commercial (statut + suivi réunis, avec ce qui a changé).
- **Annuler** (action en lot, ligne par ligne) : statut « Annulée », date posée, stock restitué **une fois** (deuxième passage : message, rien d'autre).

### Justificatifs (BR-PAY-06)
Liste : **en attente d'abord**, colonne « montant = total » (vrai / faux / vide). Confirmer ou refuser, un par un, en lot ou depuis la commande ; la
vérificatrice et la date sont enregistrées. Un refus **exige une note** (règle posée sur `PaymentProof.clean`) : en lot, une page intermédiaire la
demande et l'envoie telle quelle à chaque cliente. Les décisions en lot ne touchent que les justificatifs **en attente**. Ni ajout ni suppression.

### Autres garde-fous
Activation d'un produit conditionnée (BR-CAT-06, après l'enregistrement des images) ; inlines selon le type (personnalisations et accessoires
recommandés = vêtements) ; magasin avec réservations en cours : reste actif + avertissement ; créneau déjà confirmé : message clair, jamais un 500 ;
rôle « personnel de magasin » sans magasin refusé ; singletons (identité, réglages de commande, accueil, à propos, contact, 404) sans ajout ni suppression ;
document légal : slug limité à `terms` / `privacy` puis figé ; « Achat vérifié » non saisissable ; import / export des produits et catégories avec `full_clean`.

### Bugs trouvés par les tests
La décision d'un justificatif prise depuis la page de la commande n'enregistrait pas la vérificatrice (un hook d'inline n'est jamais appelé par l'admin) ;
le message de conflit de créneau était celui de la contrainte SQL.

### À trancher / à surveiller
- **Rôle « admin » du profil ≠ super-utilisateur** : `UserProfile.role = admin` ouvre la file des réservations du site mais pas l'administration ; seul un
  super-utilisateur supprime une commande. À aligner si vous voulez un administrateur non super-utilisateur.
- **Commande annulée puis payée** : toujours manuel (voir étape 6).
- « Statistiques » (`/admin/statistiques/`) : faite à l'étape 8.

### Vérification
`python verify_admin.py` (97 vérifications, vrais gabarits d'administration et vrais formulaires postés) ; les autres scripts restent verts.


## Étape 8 — Statistiques (`/admin/statistiques/`)

Fichiers : `core/metrics.py` (filtres, chiffres, séries, SVG, CSV), `core/admin_views.py`, `core/templates/admin/core/` (page, deux partiels, index
de l'administration avec le lien), `core/templatetags/core_extras.py` (`money`), `core.utils.format_money`, route `statistiques` montée **avant**
`admin.site.urls` dans `config/urls.py` (sinon l'administration l'avalerait).

- **Accès** : administrateur et Commercial (matrice des droits, spéc. 4.6). Autre membre du personnel : 403 (export compris) ; visiteuse ou cliente :
  redirection vers la connexion de l'administration. Le compteur « justificatifs à vérifier » est **réservé à l'administrateur**.
- **Une seule source** : `parse_filters` → `filtered_orders` alimente chiffres, graphiques, tableaux **et** CSV ; une valeur de filtre invalide retombe sur
  « pas de filtre ». Filtres : période (préréglages et dates libres, regroupement auto / jour / semaine / mois), statut, mode et état du paiement,
  livraison, wilaya (désactivées comprises), type de produit, catégorie, avec compte / invitée.
- **Chiffres** : chiffre d'affaires, commandes, panier moyen, pièces = commandes **non annulées** ; livré, livraison, remises, TVA sur les mêmes ; annulées
  (nombre, taux = annulées ÷ toutes) ; variation contre la période précédente de même durée (aucune pour « depuis toujours »).
  Répartitions : statut, mode de paiement, **état du paiement**, livraison, dix premières wilayas, catégorie, type, meilleures ventes avec leur part.
  Filtre produit / catégorie : commandes contenant une ligne correspondante (total complet) ; tableaux produit = lignes correspondantes seulement.
- **Panneau « à traiter »** (ignore les filtres) : commandes à préparer, justificatifs en attente, paniers avec articles et leur valeur, **stock bas au
  seuil propre à chaque pièce** (hors précommandes et pièces inactives, épuisées d'abord).
- **Graphiques** : barres SVG calculées côté serveur (aucune bibliothèque, rien d'un CDN), regroupement en Python (fonctionne sans tables de fuseaux MySQL).
  Coordonnées avec point décimal (la localisation française les écrirait avec une virgule : `{% localize off %}`).
- **Argent** : `6 900 DA` (espace fine insécable, virgule, pas de décimale sur un entier) — `format_money` / filtre `money`, format du design system.
- **Export CSV** : exactement les commandes filtrées, annulées comprises ; **point-virgule, virgule décimale, BOM, libellés lisibles** (s'ouvre tel quel dans Excel
  en français) ; nom `nayra-commandes-AAAAMMJJ.csv` ; les champs saisis par une cliente (nom, e-mail, téléphone) sont **neutralisés contre l'injection de
  formule** (`=`, `+`, `-`, `@` → préfixe `'`).

### Bugs corrigés en chemin
- `core.constants.get_wilaya_name` ne connaissait que les wilayas **actives** : une wilaya désactivée s'affichait par son code sur les commandes passées
  (factures, suivi, statistiques) ; elle garde maintenant son nom.
- Par rapport au bike : stock bas figé à 3, « justificatifs » = commandes en vérification, libellés anglais, export sans protection contre les formules,
  réservé au seul super-utilisateur (la spéc. y admet le Commercial).

### À trancher / à surveiller
- **Le Commercial voit le chiffre d'affaires** (la matrice dit « ✅ (staff) »). S'il ne doit voir que les commandes, retirer `is_commercial` de
  `metrics.can_view_statistics` : une ligne.
- **Export Excel français** : points-virgules et virgules décimales ne conviennent pas à un import automatique ; dites-le si un autre outil le lit.
- « Commandes à préparer » = statut « En traitement », y compris une commande par carte pas encore payée ou un virement sans justificatif.
- « Paniers avec des articles » compte tous les paniers non vides, sans limite d'âge (les paniers d'invitées s'accumulent : une purge reste à décider).

### Vérification
`python verify_admin.py statistics` (51 vérifications : chiffres exacts sur un jeu de six commandes, chaque filtre, période précédente, regroupement, panneau,
CSV, accès par rôle, rendu de la page) ; `python verify_admin.py` : 148 au total.


## Étape 9 — Gabarits d'e-mail

Fichiers : `templates/emails/` (le gabarit de base, 9 éléments partagés, **21 gabarits**), `core/emails.py::html_to_text`, `EMAILS.md` (inventaire et
contexte de chacun). Tout est en français, vouvoiement, argent « 6 900 DA » (filtre `money`), couleurs du design system (prune, porcelaine, grenade, rose).

- **Habillage** : styles en ligne (les messageries ignorent `<style>`), tables, 560 px ; Georgia et Arial remplacent Bodoni Moda et Manrope (aucune police
  web ne se charge dans un e-mail). Aucune image : un logo exigerait une URL publique et serait bloqué par défaut.
- **Version texte** (`html_to_text`) : balises, `<title>`, styles et scripts retirés, entités décodées (`×`, `→`), lignes vides écrasées. **Chaque bouton répète son
  URL en clair** : c'est ce qui rend le texte brut utilisable, et le lien reste atteignable quand les styles sont bloqués.
- **Sécurité** : l'échappement automatique protège tout champ saisi (prénom, note de la cliente, motif de refus, message de contact) ; la note d'un refus est
  reproduite mot pour mot, retours à la ligne conservés (`white-space:pre-line`), jamais interprétée comme du HTML. Le compte de virement est toujours lu dans
  `CompanyInfo`, jamais écrit dans un gabarit.
- **Contenu propre à chaque cas** : confirmation selon le mode de paiement (carte avec lien de reprise, virement qui annonce le second e-mail, commande manuelle) ;
  statut « Expédiée » / « Livrée » / « Annulée » avec leur phrase ; lignes de suivi « ancien → nouveau » ; paiement non abouti selon l'issue (expiré / interrompu /
  refusé par la banque) sans jamais dire « refusé » ; réservations avec date en français, magasin, adresse, et pour une retouche **la formule et son prix** (P15).
- **Destinataires** : justificatifs → boîte admin seule (jamais le Commercial) ; alertes d'ajout au panier, favoris, avis, commandes → admin + Commercial ; la boîte du
  magasin reçoit les demandes de réservation.
- **Ajouts au code** : `payment_url` et `delivery_wilaya_name` dans le contexte de la confirmation, `previous_status_label` dans l'alerte Commercial (sinon le code
  technique « processing » s'affichait), `html_to_text`.

### À relire / à trancher
- **Les textes sont de moi** : à relire par quelqu'un de la marque (ton, formules de politesse, phrases d'état). Rien d'autre n'a été promis que ce que le code
  garantit ; la seule consigne ajoutée est « apporter la pièce à retoucher ».
- **Paiement échelonné et Protection** : l'e-mail de confirmation les nomme mais n'affiche aucun prix (le total de la commande ne les inclut pas, BR-CHK-08).
  À confirmer avec le métier avant de promettre un montant dans un e-mail.
- **Pas de lien de désinscription** : e-mails transactionnels et alertes internes seulement ; l'opt-out des mises à jour de statut existe côté compte.
- **Non testé ici** : le rendu dans Gmail, Outlook et mobile (le contrôle porte sur le HTML et le texte produits). Mode sombre non géré (`color-scheme: light`).

### Vérification
`python verify_emails.py` (101 vérifications) : les vrais gabarits rendus par les vrais événements ; chaque e-mail est contrôlé (marque, français, liens absolus répétés
dans le texte, aucun gabarit cassé), puis cas par cas (contenu, destinataires, pièces jointes, échappement, un seul e-mail par événement).


## Étape 10 — Commandes de seed

Fichiers : `core/management/commands/` (`seed_minimal`, `seed_full`, `test_staff_mail`, `_seed_utils`, `_seed_data`), `content/legal_seed.py`, `build.sh`,
`.gitignore`. Contrôle : `python verify_seeds.py` (64 vérifications).

| Commande | Pour quoi | Sème |
|---|---|---|
| `seed_minimal` | **production** | 58 wilayas, langues, créneaux, réglages de commande, identité de l'entreprise (« À renseigner » là où seule l'entreprise sait), textes de pages par défaut, **documents légaux en brouillon visible**, et un administrateur **seulement si** on donne `--admin-email` ET `--admin-password` (ou `SEED_ADMIN_EMAIL` / `SEED_ADMIN_PASSWORD`). |
| `seed_full` | **démonstration (DEBUG)** | `seed_minimal` + 18 pièces (couleurs, tailles, personnalisations, caractéristiques, pièces liées et recommandées ; une épuisée, une en précommande, deux à stock limité, une retirée), 4 magasins, livraison, plans à 0 %, Protection, retouches, FAQ, journal, 3 clientes, un Commercial, un compte de magasin, un administrateur, **5 commandes dans 5 états**, 5 réservations, 5 avis, 2 messages. |
| `test_staff_mail [--to X]` | vérifier l'envoi sur l'hôte | un vrai message de test par les vrais réglages de messagerie. |
| `build.sh` | déploiement | installe, migre, `seed_minimal`, `collectstatic`, `check --deploy` — jamais `seed_full`. |

### Règles tenues (spéc. 11.3)
- **P5 idempotent** : relancer ne change la taille d'aucune table (testé sur les 10 apps) ; une ligne qui existe est laissée telle quelle — prix, stock, téléphone, identité,
  texte légal validé, activation d'une wilaya modifiés en administration ne sont **jamais écrasés**. Les commandes et réservations de démonstration sont créées **une fois**
  (repérées par leurs adresses `…demo@example.com`). Les six lignes de suivi sont créées par le signal de commande : le seed les **met à jour**, ne les recrée jamais.
- **P6** : chaque compte de démonstration se connecte **par e-mail** avec la vraie vue de connexion (le nom d'utilisateur diffère de l'e-mail).
- **Les commandes passent par le vrai code** (`create_order_from_cart`) : stock décrémenté, garde-robe, état de paiement, e-mails viennent des signaux, pas d'un raccourci.
- **Aucun e-mail ne part pendant un seed**, aucun accès réseau (images produites localement avec Pillow, déterministes, aux couleurs de la marque).
- **Aucun identifiant par défaut** : sans mot de passe fourni, `seed_minimal` ne crée aucun administrateur. `seed_full` est refusé hors `DEBUG` (mot de passe de démonstration
  connu : `Demo-Nayra-2026`, ou `--demo-password` / `SEED_DEMO_PASSWORD`) sauf `--force`. Les adresses de démonstration sont en `@example.com`.
- **Compte de virement** : vide en production (BaridiMob n'est proposé qu'avec un vrai RIP). En démonstration, un RIP **factice** `00799999000000000000` dont la note le dit.
- **Documents légaux** (`terms`, `privacy`) recréés s'ils manquent (jamais par une migration seule) ; chaque texte commence par « Version provisoire — à faire valider par un juriste » :
  la mention reste à l'écran tant qu'un juriste n'a pas relu, plutôt qu'un texte non relu passe pour définitif.

### À trancher / à surveiller
- **`seed_minimal` ne sème ni produits, ni magasins, ni tarifs, ni FAQ** : ce sont des décisions de l'entreprise (prix, adresses, délais promis). Importez-les (import CSV des produits et catégories
  dans l'administration) ou partez de `seed_full`. Dites-moi si vous préférez une version « minimale » qui contienne quelques pièces.
- **Textes légaux : ce sont des brouillons** de ma part, pas des conseils juridiques (durée de conservation, retours, rétractation sont laissés à compléter).
- **Prix, délais et promesses de service de `seed_full` sont des exemples** (Protection, retouches, délais de livraison, 0 %).
- **Garde-robe et annulation** : une commande annulée garde ses entrées de garde-robe (décision de l'étape 2, « laissée à l'administration »). La commande annulée d'Amel en
  démonstration montre le cas : elle « possède » une veste qu'elle n'a pas reçue. À trancher : retirer ces entrées à l'annulation ?
- `RC`, `NIF`, adresse et téléphone de `seed_full` sont fictifs : à remplacer avant toute mise en ligne (la sortie de `seed_minimal` les liste).

## Étape 11 — Gabarits de pages : base et accueil (EN COURS)

Fait dans cette partie : `templates/base.html`, `core/static/{css/theme.css, css/pages.css, js/base.js, img/favicon.svg}`,
`catalog/_product_card.html`, `catalog/_star_rating.html`, `content/home.html`, `content/404.html`, `content/_home_image.html`.
Reste : toutes les autres pages (voir « Ordre conseillé » ci-dessous).

**Règles tenues (design system)**
- Le balisage partagé (annonce, en-tête, méga-menu, tiroir mobile, barre basse, toasts, pied de page) n'existe que dans `base.html`.
- `theme.css` = jetons + composants partagés ; `pages.css` = mises en page de pages. On n'édite pas `theme.css` page par page.
- Contenu visible sans JavaScript : les états « à révéler » (`.reveal-ready`) ne sont posés qu'une fois GSAP chargé ; GSAP n'est chargé que par les gabarits éditoriaux (`{% block gsap_scripts %}`), jamais par `base.html`.
- Un seul rendu d'argent : `{{ montant|price }}` (alias de `money`) ; étoiles : `{% star_rating note taille %}` ; `get_spec`, `dict_get` dans `catalog/templatetags/catalog_extras.py`.
- Cœur, comparaison et « Ajouter au panier » de la carte sont de vrais formulaires POST avec jeton CSRF et `next` ; le bouton d'ajout n'existe pas sur une pièce épuisée.
- Libellé de stock : `Product.availability_label` (« Plus que n » en stock limité) et `Product.is_sold_out` — une seule source, jamais de `{% if %}` en chaîne.
- Le bandeau d'annonce lit le nombre réel de wilayas actives (`active_wilaya_count`, processeur de contexte) : jamais une couverture figée.
- Les réseaux sociaux du pied de page n'apparaissent que si l'URL est saisie dans la fiche entreprise.
- Accueil : tuiles de catégories = catégories actives ayant une pièce EN LIGNE, avec la photo de cette pièce (`category_tiles`) ; chaque emplacement d'image retombe sur la photo du vêtement vedette.

**Vérification** : `python verify_templates.py` (30 contrôles, VRAIS gabarits sur base `seed_full` : français, aucune balise résiduelle, aucun lien mort, CSRF sur tous les POST, quatre états de stock, compteurs, toasts, 404 personnalisé). `verify_views.py` continue d'utiliser des gabarits factices.
Contrôle visuel fait au navigateur (Chromium) à 1440 px et 390 px : aucun débordement horizontal, aucune erreur console.

**Ordre conseillé pour la suite**
1. Catalogue : `catalog/shop.html`, `accessories.html`, `search.html`, `product_detail.html`, `favorites.html`, `compare.html`, `look_builder.html`
2. Panier et commande : `cart/cart.html`, quatre étapes de `orders/checkout_*.html`, confirmation, paiement, suivi, facture, recherche invité, liste
3. Compte, connexion, inscription
4. Magasins, essayage, retouches, file du magasin, programmes
5. Aide, contact, journal, à propos, pages légales
6. Le panier AJAX, le total « Composer ma tenue » et les suggestions de recherche s'ajoutent dans `base.js` avec leurs pages.

## Étape 12 — Gabarits de pages : boutique, accessoires, fiche produit

Fait : `catalog/shop.html`, `accessories.html`, `product_detail.html`, partiels `_filter_sidebar.html`, `_listing.html`, `templates/_page_header.html`.
Reste : `search.html`, `favorites.html`, `compare.html`, `look_builder.html`, puis panier et commande, compte, magasins, aide (voir l'ordre de l'étape 11).

**Règles tenues**
- Filtres = formulaire GET unique (`#filterSidebar`) ; envoi automatique sur ordinateur, tiroir + bouton « Appliquer » sur mobile. Le tri est le même `<select>` relié par `form=`.
- Curseur de prix : `catalog.utils.price_ceiling()` (maximum actif arrondi aux 500 DA). Un curseur laissé au maximum n'est PAS un filtre (pas de « Réinitialiser »). Sa position vient de `form.slider_value`, jamais de la saisie brute (`?max_price=abc` reste une page 200).
- Fiche : galerie CSS scroll-snap ; options en boutons radio `option_group_<pk>` ; totaux (`#pdpTotal`, `#stickyPrice`) recalculés dans `base.js` à partir des suppléments ; aucune taille présélectionnée (la barre collante et le serveur demandent « Veuillez choisir une taille. ») ; « Acheter maintenant » = second bouton d'envoi `name="next"` vers le tunnel de commande.
- Barre d'achat collante : visible seulement quand `#purchaseAnchor` (hauteur réelle 1 px) sort de l'écran ; au-dessus de la barre basse sur mobile.
- Icônes : uniquement Boxicons 2.1.4 réels (`bxs-truck`, pas `bx-truck`).
- `/panier/` répond encore 500 tant que `cart/cart.html` n'existe pas (prochaine étape) : l'ajout au panier fonctionne et le compteur se met à jour.

**Vérification** : `python verify_templates.py` — 63 contrôles (boutique, accessoires, fiche : 5 vs 4 tris, filtres, état vide, requête bricolée, CSRF sur chaque POST, suppléments « Inclus » / « + n DA », états épuisé / précommande, 404). Contrôles navigateur : filtres, tiroir mobile, galerie, onglets et `#reviews`, totaux d'options, barre collante.

## Étape 13 — Gabarits de pages : recherche, favoris, comparer, composer ma tenue

Fait : `catalog/search.html`, `favorites.html`, `compare.html`, `look_builder.html`.
Reste : panier et les quatre étapes de commande (confirmation, paiement, suivi, facture, recherche invité, liste), puis compte / connexion, magasins et programmes, aide / contact / journal / pages légales. `/panier/` répond encore 500 tant que `cart/cart.html` n'existe pas.

- **Recherche** : formulaire GET unique, pastilles Tout / Vêtements / Accessoires (changement = envoi). Suggestions pendant la frappe = AJAX n° 3 (`base.js`, 200 ms de retard, 2 caractères minimum, requête précédente annulée, squelette puis liste ; flèches / Entrée / Échap ; DOM construit en `textContent`). Sans JS : Entrée charge la grille. Un nom qui contient la saisie passe avant une mention en description (`catalog.utils.search_products`).
- **Favoris** : carte sans boutons du bas (`hide_cta`), actions propres à la page (« Déplacer vers le panier » absent si épuisé, « Retirer », « Tout déplacer »). Invité : invitation à se connecter.
- **Comparer** : tableau à colonne de libellés collante (défilement horizontal sur mobile), lignes qui diffèrent teintées, lien partageable `?ids=` (bouton « Copier » visible seulement avec JS), liste d'ajout jusqu'à 4 pièces.
- **Composer ma tenue** : étapes numérotées par la boucle `steps` de la vue (`step.key`, et `step.group` pour les options). Total = AJAX n° 2 (`/composer-ma-tenue/total/`, un aller-retour par option ou accessoire coché, requête précédente annulée, lignes et total repeints en `textContent`). Boutons du récapitulatif reliés au formulaire par `form="lookForm"` ; barre basse mobile avec le même total.
- **Écart au code de l'étape 12 (backend)** : `cart.views.add_to_cart_view` accepte des champs répétés `accessory` ; chaque accessoire RECOMMANDÉ pour la pièce (identifiants étrangers ou invalides ignorés) devient sa propre ligne (1 unité, première couleur / taille). La pièce est ajoutée même si un accessoire échoue.
- Vérification : `verify_templates.py` — 99 contrôles ; navigateur : suggestions au clavier, pastilles, favoris (ajout / déplacement / retrait), comparaison (3 colonnes, lien partagé dans une autre session, effacement), total en direct, ajout d'une tenue complète, erreur « Veuillez choisir une taille. », barre mobile.

## Étape 14 — Gabarits de pages : panier et tunnel de commande, étapes 1 à 4 (EN COURS)

Fait : `cart/cart.html`, `orders/checkout_information.html`, `checkout_delivery.html`, `checkout_payment.html`, `checkout_review.html`, partiels `orders/_checkout_stepper.html`, `orders/_checkout_summary.html`, `_order_summary_rows.html`, `_form_field.html`.
Reste : `orders/order_success.html` (**la validation de la commande redirige vers elle : 500 tant qu'elle n'existe pas**), `order_payment.html`, `order_track.html`, `order_invoice.html`, `order_detail.html`, `order_list.html`, `guest_order_lookup.html` ; puis compte / connexion, magasins et programmes, aide / contact / journal / pages légales (recherche FAQ = dernier AJAX).

- **Panier** (AJAX n° 1, `base.js`) : quantité (± ou saisie, 250 ms de retard), retrait et code promo se font « en place » (POST + `X-Requested-With`) : ligne, récapitulatif (`data-sum`), badge d'en-tête et compteur de lignes sont repeints ; dernière ligne retirée = rechargement vers l'état vide ; erreur = message et ancienne valeur rétablie. Sans JS : trois vrais POST + redirection (bouton « Mettre à jour » visible, masqué avec `.js`). Le titre compte les lignes, pas les unités. Aucun contrôle ne retire un code promo.
- **Récapitulatif** : un seul balisage (`_order_summary_rows.html`) pour le panier et le tunnel. « Offerte » = frais à zéro ; « Calculée selon votre wilaya » tant que la livraison est inconnue ; note « Livraison et TVA calculées une fois l'adresse et le mode choisis ». Repliable sous 860 px (`<details>` refermé par `base.js`).
- **Tunnel** : stepper (`aria-current`, étapes faites = liens de retour, ligne « Étape n sur 4 » sous 860 px). Étape 2 : le barème de toutes les wilayas est livré en `json_script` ; changer de wilaya repeint frais et délai sans requête. Étape 3 : carte grisée avec la note configurée tant que les cartes sont coupées, BaridiMob masqué sans RIP/CCP, plan échelonné seulement avec la carte (la sélection se vide si on change de mode). Étape 4 : « Valider la commande » dans la page ET dans le récapitulatif (`form="placeOrderForm"`), tous deux verrouillés à l'envoi (`base.js` verrouille aussi les boutons reliés par `form=`).
- Les erreurs de formulaire sont reliées à leur champ (`aria-describedby`, `aria-invalid`) par `base.js`.
- Vérification : `verify_templates.py` — 141 contrôles (dont panier : lignes vs unités, options pricées, promo valide / invalide ; tunnel : étapes verrouillées, erreurs, barème JSON, carte refusée côté serveur, commande créée, total vérifié = total facturé). Navigateur : parcours complet panier → vérification sur ordinateur et mobile, 0 px de débordement.


## Gabarits — pages de commande (livrées)

`order_success`, `order_payment` (carte / virement, historique des justificatifs), `order_list`, `order_detail`, `order_track` (6 étapes), `order_invoice` (impression A4), `guest_order_lookup`, plus les partiels `_order_lines`, `_order_facts`, `_payment_chip`, `_payment_cta`. `verify_templates.py` : 181 vérifications.

## Gabarits — comptes (livrés)

`accounts/login.html`, `register.html` (critères du mot de passe cochés en direct, version `<noscript>`), `account.html` (six onglets : liens `?onglet=` qui fonctionnent sans JS, bascule sans rechargement avec JS ; `#garde-robe` ouvre la garde-robe), partiel `_booking_badge.html`, et `orders/_order_card.html` partagé avec la liste des commandes. `verify_templates.py` : 204 vérifications.

## Gabarits — réservations (livrés)

`bookings/fitting.html`, `alteration.html` (cartes de formule = boutons radio, valables sans JS), `fitting_confirmation.html`, `alteration_confirmation.html`, `store_queue.html` (une action = un formulaire POST), partiels `_booking_header`, `_confirmation`, `_queue_actions`. Le prix de chaque pièce est affiché dans l'option du menu (`label_from_instance`). Le choix « Depuis ma garde-robe » affiche pièce + code, pas le nom d'utilisatrice. `verify_templates.py` : 230 vérifications.

## Gabarits — magasins, programmes, contact (livrés)

`stores/store_list.html` (recherche GET, cartes, carte `core/static/img/algeria-map.svg` cadrée sur l'Algérie, repères = liens vers la carte du magasin, surbrillance par `:target` sans JS), `programs/installment.html` (cartes de plans au taux réel, calculette : formulaire GET qui marche sans JS, `base.js` recalcule avec les données `json_script`, aucune mensualité sur les cartes), `programs/protection.html` (prix unique, prestations, franchise lue de la ligne), `support/contact.html` (onglets de service = liens `?service=`, `base.js` les bascule sans recharger). Les questions fréquentes sont des `<details>` (`.faq-item`) : elles fonctionnent sans JavaScript. Vérification : `verify_templates.py` — 275 contrôles.
## Gabarits — contenu (livrés)

`content/about.html` (héros en arche, chiffres calculés pièces + magasins, valeurs, parcours, équipe : une section vide ne s'affiche pas), `story_list.html` / `story_detail.html` (à la une + grille ; corps en texte brut rendu par `linebreaks`, jamais en HTML), `support.html` (centre d'aide : questions en `<details>`, recherche en direct AJAX n° 4 dont le rendu est fait en nœuds DOM / `textContent`, jamais en `innerHTML` ; formulaire embarqué), `terms.html` / `privacy.html` (partiel `_legal.html` ; le corps saisi en admin est le seul `|safe` du site). Vérification : `verify_templates.py` — 309 contrôles.
## Gabarits — administration (livrés)

`core/templates/admin/core/statistiques.html` (+ `_stat_bars.html`, `_stat_chart.html`, `index.html`) et `orders/templates/admin/orders/paymentproof/reject_proofs.html` existaient depuis les étapes 7 et 8 (français, fonctionnels) ; cette tranche les met aux règles du site. Plus aucun `<style>` ni attribut `style` : les règles `.mx-*` sont dans `core/static/css/pages.css` (section « Administration »), liée par la seule page de statistiques ; la largeur d'une barre est l'attribut d'un `<rect>` SVG ; le bouton « Statistiques » de l'index n'a plus que les classes natives de l'administration. Colonnes de cartes `minmax(min(380px, 100%), 1fr)` et défilement horizontal dans une carte : la page ne déborde plus à 390 px. `reject_proofs.html` : inchangé (déjà sans style en ligne). Vérification : `verify_templates.py` — 323 contrôles ; `verify_admin.py` — contrôle des barres mis à jour.

## Passe navigateur (Chromium, 1280 px et 390 px)

Corrigé : boutons blancs sur fond clair (détail et confirmation de commande, justificatif, file magasin) ; débordements à 390 px (comparateur, modes de livraison) ; barre d'achat collante écrasée sur téléphone et absente après un saut de défilement ; note invité des favoris ; filtres des statistiques et curseur de prix. Les corrections CSS sont à la fin de `core/static/css/pages.css`.
Non testé : voir « Tranche 22 — Passe visuelle » (WebKit réel, Firefox).

## Tranche 22 — Échappement des champs de fusion légaux

`content.utils.merge_company_fields` échappe maintenant chaque valeur (`django.utils.html.escape`) avant de la fusionner : le corps des pages légales est rendu avec `|safe`, donc une raison sociale « Dupont & Fils » ou une saisie contenant `<` ne casse plus le HTML et n'y injecte aucune balise. Le HTML du corps, écrit par l'équipe, n'est pas modifié. Vérifications ajoutées : `verify_utils.py` (3), `verify_views.py` (1, contexte `document_body`), `verify_templates.py` (1, page rendue) — 325 contrôles pour ce dernier.
Reste (tranches suivantes) : vérification du déploiement, contrôles visuels restants.

## Tranche 22 — Déploiement (DEBUG=False)

**Procédure** : copier `.env.example` (chaque variable y est commentée), puis `bash build.sh` (installe, migre, sème le minimum, collecte les statiques, `check --deploy --fail-level ERROR`). Démarrer avec gunicorn sur `config.wsgi`. WhiteNoise sert les statiques (hachés) et le MEDIA : ni nginx ni S3 requis.

**Obligatoire hors DEBUG** : `DJANGO_DEBUG=False`, `DJANGO_SECRET_KEY` (la clé de développement ou une valeur vide : démarrage refusé), `DJANGO_ALLOWED_HOSTS`, `SITE_URL`, `EMAIL_HOST_PASSWORD` (sans lui, les e-mails vont à la console : `nayra.W001`). Base : `DJANGO_DB_PATH` (SQLite sur disque persistant) ou `DJANGO_DB_ENGINE=mysql` + `DJANGO_DB_*` (PyMySQL, branché dans `config/__init__.py`).

**HTTPS** (actif dès que DEBUG est faux) : redirection, cookies de session et CSRF sûrs, HSTS 1 h, `CSRF_TRUSTED_ORIGINS` = `SITE_URL`. Derrière un proxy qui termine le TLS : `DJANGO_BEHIND_PROXY=True` (sinon la redirection boucle). Monter `DJANGO_HSTS_SECONDS` à 1 an une fois le site vérifié. `security.W005` / `W021` (HSTS sous-domaines / préchargement) restent affichés : engagements à prendre à la main.

**Carte CIB / Edahabia (Chargily) « indisponible »** : cause = la case *Core › Réglages de commande › paiement par carte* est **décochée par défaut** (livraison volontaire), indépendamment des clés. Pour l'ouvrir : compte ET application validés par Chargily ; `CHARGILY_KEY`, `CHARGILY_SECRET` et `CHARGILY_API_URL` du **même** environnement (test : `…/test/api/v2/` + clés `test_`; réel : `https://pay.chargily.net/api/v2/` + clés `live_`) ; cocher la case ; déclarer le webhook `https://<domaine>/paiements/chargily/webhook/`. `core/checks.py` fait échouer `check --deploy` si la case est cochée sans `CHARGILY_SECRET` (`nayra.E002`) ou si clé et URL sont de deux environnements (`nayra.E001`), et avertit si la case est cochée sur l'URL de test (`nayra.W004`). Le défaut de `CHARGILY_API_URL` reste l'URL de TEST (un oubli ne débite jamais de vraie carte). Non testé : un paiement réel de bout en bout (pas de clés Chargily ici).

**Corrigé** : (1) hors DEBUG, un fichier MEDIA envoyé en administration après le démarrage renvoyait 404 jusqu'au redémarrage (index WhiteNoise figé) ; `core.middleware` cherche maintenant le MEDIA sur le disque à chaque requête, sans sortie possible de `MEDIA_ROOT`. (2) PyMySQL était dans `requirements.txt` sans être branché : le mode MySQL ne démarrait pas. (3) Aucun réglage HTTPS : ajoutés. À prévoir plus tard : Django 6.1 déprécie `EMAIL_HOST_PASSWORD` au profit de `MAILERS` (retrait en 2028).
Vérifications : `verify_seeds.py` — 88 contrôles (24 nouveaux : sous-processus en DEBUG=False, réglages HTTPS, contrôles Chargily, MEDIA, `.env.example`).
Reste : voir « Tranche 22 — Passe visuelle ».

## Tranche 22 — Passe visuelle (administration sombre, onglets du compte, Look Builder, WebKit)

**Corrigé** (CSS dans `core/static/css/pages.css`, section « Passe visuelle » et section « Administration » ; un ajout dans `base.js`) :
- **Administration en mode sombre** (page Statistiques) : les alertes (`.mx-warn`, `.mx-out`) mesuraient 3,5–3,9:1 et les barres 2,0:1. Les couleurs passent par des variables `--mx-*` redéfinies pour `prefers-color-scheme: dark` (thème « auto ») et pour `data-theme="dark"` ; les choix explicites clair/sombre l'emportent sur le système. Mesuré : texte 7,4–8,7:1, barres 7,1:1 (sombre) ; clair inchangé ou meilleur (barres 6,3:1). Index, listes et formulaires natifs de l'administration : revus en sombre, rien à corriger.
- **Onglets du compte à 390 px** : `?onglet=preferences` ou `addresses` laissait l'onglet actif **hors écran** (barre défilante sans indice). `base.js` (`revealActiveTab`) ramène l'onglet actif dans la barre au chargement et à chaque bascule, sans faire défiler la page ; même chose pour les onglets de service du contact. Ombres de bord (CSS seul, sans JS) quand il reste des onglets à découvrir.
- **Look Builder** avec une pièce choisie (taille, doublure, accessoire) à 1280 et 390 px : total 30 600 DA identique dans le récapitulatif et la barre collante, aucun débordement — rien à corriger.
- **Durcissements WebKit** (relevés à l'audit du CSS) : barre `.dept-tabs` sans ascenseur avant Safari 18.2 ; flèches du champ quantité masquées ; champ `type=date` (date de naissance) stabilisé pour iOS.

**Vérification** : `verify_templates.py` — 333 contrôles (8 nouveaux : variables sombres, aucune couleur codée en dur dans `.mx-*`, ombres d'onglets, `revealActiveTab`, onglet actif rendu, durcissements WebKit). Les 10 scripts passent (models 81, seeds 88, utils 118, views 433, forms 175, signals 95, urls 41, admin 148, emails 101, templates 333), ainsi que `check` et `makemigrations --check`.

**Non testé** :
- **WebKit / Safari réel** : le navigateur n'a pas pu être installé ici (téléchargement bloqué). Le passage à 390 px a été fait dans Chromium avec un agent utilisateur iPhone et un écran tactile : cela ne reproduit ni le moteur ni les particularités d'iOS (champ date, barre d'adresse). À vérifier sur un vrai iPhone : onglets du compte, champ date, barre collante du Look Builder.
- **`:has()`** (état coché des accessoires du Look Builder) : iOS 15.4 et plus ; avant, la case reste cochable mais la carte n'est pas surlignée.
- Firefox ; la bascule clair/sombre faite à la main dans l'administration hors page Statistiques (seule la page Statistiques porte des couleurs propres).
- *(Traité dans « Tranche 22 — Sans style en ligne » ci-dessous.)*

## Tranche 22 — Sans style en ligne

Plus aucun attribut `style=""` dans les pages du site (14 occurrences dans 7 gabarits retirées) ; `-webkit-overflow-scrolling` retiré de `.compare-scroll`. CSS ajouté à la fin de `pages.css` (section « Sans style en ligne »), plus deux règles remplacées (`.rb-fill`, repères de carte). Même rendu à 1280 et 390 px, avec ou sans JS (aucun JS ajouté) : comparaison pixel à pixel avant / après sur accueil, boutique, fiche, comparer, composer, magasins, panier, recherche, écarts limités à l'anticrénelage des pastilles et des repères.

| Cas | Choix | Pourquoi |
|---|---|---|
| Marges de `home.html` (6) | classes `.m-0`, `.mb-28`, `.display-title.title-craft` | valeurs statiques |
| Étoiles (`_star_rating.html`) | jeu fermé `.stars.stars-sm / md / lg / xl` (.85, 1, 1.1, 1.2 rem) ; `star_rating` garde son argument, toute autre valeur = `stars-sm` | tailles réellement utilisées : défaut, 1rem (fiche, avis), 1.1rem (témoignages), 1.2rem (moyenne) ; double classe pour battre `.reviews-avg span` |
| Pastilles de couleur (composer, fiche, filtres) | partiel `catalog/_swatch.html` : `<svg class="swatch"><circle fill="…">` ; filtre `hex_color` | `fill` est un attribut, pas du style ; le filtre n'accepte que `#rgb` / `#rrggbb`, sinon la teinte neutre `#D8CDD1` (aucun texte libre ne passe, y compris une valeur hostile saisie en base) ; le bord est un second cercle (`.swatch-edge`) |
| Barres d'avis | `<svg viewBox="0 0 100 6">` + `<rect width="N">` | largeur en attribut ; `<meter>` / `<progress>` se stylent mal d'un navigateur à l'autre |
| `--cols` du comparateur | `.cols-1` à `.cols-4` | quatre pièces au maximum (6.6) ; au-delà, le repli `var(--cols, 4)` reste |
| Repères de la carte | calque `<svg class="map-pins">` : `cx="X%"` / `cy="Y%"` (pourcentages valides en SVG, point décimal garanti par `floatformat:"2u"`) ; une zone tactile de 44 px (`.map-pin-hit`), le repère (`.map-pin-mark`) ; classe `.map-pin` conservée sur le lien | les positions sont des flottants : pas de jeu fermé possible ; focus clavier = anneau sur la zone tactile |

**Exclus, justifié** : `templates/emails/` — les clients de messagerie ignorent les feuilles de style externes, les styles en ligne y sont obligatoires.

**Vérifications** (`verify_templates.py`, 333 → 371) : 30 pages (invité, connectée, 404) sans `style=` ; classes d'étoiles ; `hex_color` (valeurs hostiles) et rendu d'une valeur hostile en base ; barres d'avis ; `cols-N` ; carte (cx / cy, Alger au nord, libellés) ; `-webkit-overflow-scrolling` absent de tout `pages.css`.

**Limite** : Safari réel non testé (le focus clavier d'un `<a>` SVG y est moins fiable que sous Chromium ; le repère reste cliquable et nommé).

## Tranche 22 — Performance et accessibilité (design system 10.5 / 10.4)

**Mesure d'abord** (Chromium, 390 px, DPR 2, 25 pages, scripts jetables) : une `<h1>` et un `<main>` par page, `lang="fr"`, lien d'évitement, `aria-live` sur les toasts, aucun champ sans libellé, aucun bouton ou lien sans nom (sauf les liens-image `aria-hidden` + `tabindex="-1"` des cartes et du journal, voulus : le lien du nom les double), aucun identifiant en double, aucune `<img>` sans `alt`, `loading="lazy"` sous la ligne de flottaison. **Écarts réels** : aucune image n'avait de `srcset` ni de WebP (un original 1200×1600 partait tel quel sur un téléphone), l'image principale de l'accueil n'avait pas `fetchpriority`, la photo à la une du journal non plus.

**Corrigé**
- `core/images.py` : variantes WebP 320 / 640 / 960 / 1280 px sous `MEDIA_ROOT/_variants/<largeur>/<chemin>.webp`, jamais agrandies, écriture atomique, créées à la première demande puis mises en cache par processus ; l'original reste `src` (sans Pillow / WebP, fichier absent ou illisible : rendu d'avant, aucune erreur). `manage.py build_image_variants` les prépare d'avance (ajouté à `build.sh`).
- `{% img_attrs champ "sizes" %}` (`core_extras`) sur toutes les images téléversées : cartes (2 colonnes mobile), fiche, composer, comparer, panier, récapitulatifs, garde-robe, mégamenu, accueil, journal, à propos.
- `fetchpriority="high"` (sans `loading`) sur l'image principale : fiche (1re photo), accueil, à propos, photo à la une du journal et couverture d'un article.
- Mesure après correction (images semées de 720 px, donc gain minimal ici) : JPEG 199 → 35 Ko (accueil), 219 → 38 Ko (boutique). Sur de vraies photos de 1200×1600, la carte mobile charge la variante 640 px au lieu de l'original.

**Laissé tel quel, justifié**
- Largeur / hauteur : les conteneurs ont déjà un `aspect-ratio` en CSS, donc aucun décalage de mise en page ; des attributs supplémentaires n'ajouteraient rien (un hint de ratio faux serait pire).
- AVIF : Pillow ne l'écrit pas sans extension ; WebP seul. Un navigateur qui gère `srcset` sans gérer WebP (Safari avant 14) est négligeable ; si besoin, passer à `<picture>` avec `display: contents`.
- Budget de 1 Mo : tenu sur les 25 pages mesurées (≤ 510 Ko, dont ~410 Ko de socle : CSS non compressé 178 Ko, icônes Boxicons 115 Ko, polices complètes servies par la sandbox). En production : WhiteNoise compresse le CSS ; **auto-héberger Boxicons et les polices (sous-ensemble latin)**, comme le demande la section 6 du design system, reste à faire au déploiement.
- Safari réel et lecteur d'écran réel non testés ; l'audit est automatique (arbre DOM), pas un audit manuel WCAG complet.

**Vérifications** (`verify_templates.py`, 371 → 389) : variantes (largeurs et format réels, pas d'agrandissement, fichier absent / non-image sans exception, pas de fichier temporaire), `{% img_attrs %}`, huit pages dont chaque image téléversée a `srcset` + `sizes` + `alt` + `lazy` ou `fetchpriority`, image principale prioritaire, `build_image_variants`.

## Extension — mot de passe oublié (tranche 23)

**Extension volontaire, pas un miroir de la base.** La spécification classe le « mot de passe oublié » hors périmètre (annexe B) ; il est ajouté ici sur demande. Tout ce qui ne tient plus est listé dans `SPEC_DELTA.md` (les fichiers de spécification joints ne sont pas modifiés).

Archive : `nayra_backend_23_password_reset.zip`.

**Parcours** (vues en fonctions, PRG, CSRF partout, aucun nouvel AJAX, tout marche sans JS)
- `/mot-de-passe-oublie/` : e-mail seul. `/mot-de-passe-oublie/envoye/` : page unique. `/reinitialisation/<uidb64>/<jeton>/` : nouveau mot de passe. `/reinitialisation/terminee/` : fin. Lien « Mot de passe oublié ? » sur la page de connexion.
- Construit sur `default_token_generator` (pas sur les vues d'authentification de Django). Le jeton signe l'identifiant, le hachage du mot de passe et la dernière connexion : il expire seul (`PASSWORD_RESET_TIMEOUT` = 1 h), ne sert qu'**une fois**, et devient caduc si la cliente se connecte entre-temps.
- **Aucune énumération de comptes** : même redirection vers la même page « envoyé » que l'e-mail existe, soit inconnu, désactivé ou sans mot de passe utilisable. La recherche du compte et l'envoi se font **après** la décision, dans `send_after_commit` (`accounts.notifications`). Réserve : avec `NOTIFY_ASYNC=False` (défaut) l'envoi se fait dans la requête, donc un e-mail réel allonge la réponse de quelques centaines de ms ; mettre `NOTIFY_ASYNC=True` derrière un processus durable supprime cet écart de temps.
- **Limite** : 5 demandes par heure et par e-mail, et 5 par heure et par IP (`PASSWORD_RESET_LIMIT` / `_WINDOW`). Chaque demande compte, que le compte existe ou non ; refus 429 avec « Trop de demandes pour le moment. Veuillez réessayer dans une heure. » (identique dans tous les cas). L'IP est `REMOTE_ADDR` (les en-têtes `X-Forwarded-For` sont falsifiables). **À surveiller** : le compteur passe par le cache Django ; sans `CACHES` (mémoire locale) il est **par processus** ; avec plusieurs workers gunicorn, déclarer un cache partagé pour une limite exacte. Derrière un proxy sans `REMOTE_ADDR` réel, toutes les clientes partageraient une IP : régler le proxy avant d'activer.
- **Nouveau mot de passe** : même règle BR-ACC-03 et mêmes messages qu'à l'inscription, écrits une fois (`NewPasswordForm`, dont héritent `RegisterForm` et `SetNewPasswordForm`) ; même partiel de critères en direct (`accounts/_password_rules.html`, `base.js` inchangé). Changer le mot de passe déconnecte toutes les autres sessions (Django compare le hachage dans la session) ; la cliente n'est **pas** connectée d'office.
- **Lien périmé, déjà utilisé ou abîmé** : une page « Ce lien n'est plus valable » avec une seule action (demander un nouveau lien), jamais une erreur 500. Pages du jeton : `Cache-Control: no-store`, `noindex`, `<meta name="referrer" content="same-origin">`.
- **E-mails** (`password_reset_customer`, `password_changed_customer`) : français, marque, lien absolu sur `SITE_URL`, ignorent `order_notifications_opt_in` (comme les e-mails de paiement), aucun mot de passe dedans, **aucune alerte au personnel**. Total : 23 gabarits.

**Bug trouvé par le navigateur, pas par les tests Django.** Un premier jet posait `<meta name="referrer" content="no-referrer">` pour que le jeton ne parte pas vers les CDN : Chromium envoie alors `Origin: null` sur le POST du formulaire et Django répond **403 CSRF**. Le client de test Django n'envoie pas cet en-tête, donc la vérification passait. Corrigé en `same-origin` (rien vers les CDN, `Origin` valide) ; `verify_templates.py` fige les deux faits.

**Choix et limites**
- Pas de connexion automatique après la réinitialisation (la page « terminée » propose « Se connecter »).
- Pas de validateurs `AUTH_PASSWORD_VALIDATORS` en plus de BR-ACC-03 (inscription non plus) : même règle partout.
- Aucune donnée de démonstration nécessaire (pas de modèle ajouté, **pas de migration**) : `seed_full` / `seed_minimal` inchangés ; `makemigrations --check` propre.
- Le jeton dépend de `last_login` : une connexion entre la demande et le clic invalide le lien (voulu, testé).

**Passe navigateur** (Chromium, 1280 et 390 px, polices et Boxicons servies depuis des copies npm locales) : connexion → lien → demande → « envoyé » → nouveau mot de passe (critères en direct : 0 puis 4 cochés) → refus d'un mot de passe faible avec 4 erreurs → « terminée » → lien réutilisé. Aucun débordement horizontal, aucune erreur JS. Comparaison pixel à pixel avec la tranche 22 (même base, même `media/`) : inscription, accueil et contact **identiques** (le partiel partagé ne change rien) ; connexion : +42 px, la ligne du lien. Pastille d'avertissement (`.success-icon.warn`) ajoutée pour la page « lien non valable » (section datée de `pages.css`). Safari réel et lecteur d'écran réel : non testés.

**Vérifications** (toutes passent, base `db.sqlite3` neuve avant `verify_models`) : models 81, seeds 88, **utils 118 → 124**, **views 433 → 467**, **forms 175 → 181**, signals 95, **urls 41 → 42**, admin 148, **emails 101 → 110**, **templates 389 → 410** ; `manage.py check` et `makemigrations --check` propres.

---

## Extension — retours et remboursements (tranche 23, sous-étapes 2a : modèles, 2b : transitions, effets, e-mails, statistiques, 2c : pages de la cliente, 2d : administration, 2e : contenu et juridique)

**Extension volontaire, pas un miroir de la base.** La spécification classe les retours et remboursements hors périmètre (annexe B : « `ReturnRequest`, windows, restock rules » ; section 11.4 : « Exchange or return ❌ Parked »). Ils sont ajoutés sur demande, par sous-étapes (2a modèles · 2b signaux / e-mails / statistiques · 2c pages cliente · 2d administration · 2e contenu et juridique). **Livrées ici : 2a à 2e** (modèles, règles, transitions, effets, e-mails, statistiques, pages de la cliente, administration, contenu et juridique). Tout ce qui ne tient plus dans les spécifications est dans `SPEC_DELTA.md` ; la spécification fonctionnelle mise à jour (cible, après décisions) est `nayra_functional_spec_v2.1.md` (les fichiers d'origine ne sont pas modifiés).

Archive de cette étape : `nayra_backend_23_2e.zip` (les précédentes : 2a, 2b, 2c, 2d).

### Décisions retenues (les dix, toutes à la valeur recommandée)

| # | Sujet | Décision |
|---|---|---|
| 1 | Qui démarre un retour | Cliente connectée depuis sa commande ; invitée par la session de commande ou référence + e-mail (même contrôle d'accès que la commande) |
| 2 | Commandes et délai | Commandes **Livrées** seulement ; **14 jours** après l'étape « Livrée » ; délai modifiable (`CheckoutSettings.return_window_days`, 1 à 90) |
| 3 | Articles | Vêtement ou accessoire ; **exclus** : lignes personnalisées (option payante) et produits marqués non retournables (`Product.is_returnable`) |
| 4 | Résolution | **Remboursement seul** ; l'échange viendra plus tard |
| 5 | Motifs | Liste fixe : taille, défaut, ne correspond pas, changé d'avis, autre ; photo proposée pour « défaut » (règles du justificatif de paiement : PDF/JPG/PNG/WEBP, 10 Mo) |
| 6 | Qui décide | Administrateur approuve / refuse / rembourse ; Commercial reçoit et marque « reçu » sans rembourser (2d) |
| 7 | Mode de remboursement | **Manuel** : virement, CCP / BaridiMob, espèces en magasin, saisi par le personnel avec une référence ; API Chargily plus tard |
| 8 | Montant | Prix payé des articles (après part de remise) + part de TVA ; livraison d'origine remboursée **seulement** pour un motif vendeur (défaut, ne correspond pas) ; frais de retour à la charge de la cliente sauf motif vendeur |
| 9 | Remise en stock | À « reçu en bon état », jamais automatique ; défectueux = pas de remise en stock |
| 10 | Garde-robe | Entrée conservée et marquée « Retournée » quand le retour est remboursé ; ses réservations de retouche restent |
| + | Marqueur « Remboursé » sur la commande | **Non retenu** (valeur par défaut gardée en 2a et 2b) : `payment_state` n'est pas touché (BR-PAY-09 reste intact, aucune migration sur `Order`). Le remboursement se lit sur le retour. Question posée une fois en fin de 2b. |

### Modèles (app `orders`, migration `orders/0002`)

- **`ReturnRequest`** : référence `RET-{AAAA}-{NNNN}`, commande (FK protégée), cliente (nullable), **instantané du contact** (copié de la commande), statut, motif, commentaire, photo, **estimation figée** (`items_amount`, `shipping_amount`), décideur / date / note, réception (qui / quand), dates de remboursement et d'annulation.
- **`ReturnItem`** : ligne de commande + quantité, instantanés (nom, prix unitaire, options), **montant remboursable** figé, état à la réception (`good` / `damaged`), `restocked_at`.
- **`RefundRecord`** (un par retour) : montant, mode (`bank_transfer` / `ccp` / `cash_store`), référence, date, enregistré par.
- Statuts (français, **un seul dictionnaire** `RETURN_STATUS_BADGE_CLASSES` vers les quatre classes de commande) : Demandé → `processing`, Approuvé et Reçu → `shipped`, Remboursé → `delivered`, Refusé et Annulé → `cancelled`.
- Ajouts hors `orders` : `Product.is_returnable` (catalog 0002), `CheckoutSettings.return_window_days` (core 0002), `WardrobeEntry.returned_at` (accounts 0002 ; le marquage est fait en 2b).

### Règles métier

| Règle | Contenu |
|---|---|
| **BR-RET-01** | Commande « Livrée » et demande au plus tard `délai` jours après l'étape « Livrée » (date locale ; une commande livrée sans date d'étape retombe sur `updated_at`) |
| **BR-RET-02** | Quantité ≤ unités de la ligne non déjà engagées ; **demandé, approuvé, reçu et remboursé** consomment les unités, **refusé et annulé** les libèrent : une unité n'a jamais deux retours vivants |
| **BR-RET-03** | Seules les lignes retournables comptent : ni option payante, ni produit marqué non retournable ; une ligne dont le produit a disparu reste retournable (instantané) |
| **BR-RET-04** | Une demande contient au moins une ligne ; un motif connu ; une photo seulement pour « défaut » |
| **BR-RET-05** | Une seule formule, `orders.returns.build_return_pricing`, pour l'aperçu, la demande et le plafond du remboursement. Article : `prix × quantité × (sous-total − remise + TVA) / sous-total`, arrondi demi-haut ; livraison : `livraison × valeur retournée / sous-total` pour un motif vendeur seulement ; jamais au-delà du payé (total − livraison, livraison), **retours déjà engagés déduits** ; l'enregistrement du remboursement ne peut dépasser l'estimation |
| **BR-RET-06** | Les statuts n'avancent que vers l'avant (`RETURN_TRANSITIONS`) ; **refusé, annulé et remboursé sont définitifs** ; appliqué dans `save()` : aucun chemin (admin, shell, script) ne le contourne |
| **BR-RET-07** | Écriture unique : référence, commande, contact, motif, commentaire, estimation ; sur `ReturnItem` ligne, quantité, instantanés et montant ; le montant d'un `RefundRecord` |
| **BR-RET-08** | Un refus porte une note, affichée telle quelle à la cliente |
| **BR-RET-09** | Remise en stock seulement pour « reçu en bon état », jamais pour le motif « défaut », jamais deux fois (`restocked_at`) — règle portée par `ReturnItem.should_restock` ; l'effet (signal) arrive en 2b |
| **BR-RET-10** | Un remboursement ne s'enregistre que pour un retour « Reçu », avec une référence obligatoire ; un seul par retour |
| **BR-RET-11** | À « Remboursé », l'entrée de garde-robe est marquée « Retournée » (2b) |
| **BR-RET-12** | Un retour **n'écrit jamais** dans la commande (prix, lignes, contact, statut) ; testé champ par champ |

### Données de démonstration (`seed_full`)

Quatre commandes livrées récemment s'ajoutent (neuf au total) et **six retours, un par statut** : Demandé (foulard, Sara), Approuvé (veste, Lina), Reçu (ensemble défectueux, abîmé), Remboursé (robe « ne correspond pas », livraison incluse, CCP), Refusé (invitée, note du personnel), Annulé (pochette, Amel). Trois cas d'inéligibilité : la commande livrée il y a 20 jours (hors délai), la robe sur mesure d'Amel (option payante), la broche (`is_returnable=False`, `returnable` dans les données). `seed_full` reste idempotent (testé : aucune table ne change de taille à la relance). Les passages d'état de la démonstration sont posés directement sur les modèles (la garde `save()` s'applique) ; la 2b les fera passer par les vraies fonctions.

### Vérifications

models **81 → 155** (éligibilité, délai éditable, montants contre un calcul indépendant, plafond cumulé, libération des unités, graphe des statuts, écriture unique, remise en stock, remboursement), seeds **88 → 97**, utils 124, views 467, forms 181, signals 95, urls 42, admin 148, emails 110, templates 410 ; `manage.py check` et `makemigrations --check` propres (base neuve avant `verify_models`). `verify_admin` : `ReturnItem` et `RefundRecord` sont « inline seulement » ; `ReturnRequest` a une administration en lecture seule (squelette, enrichie en 2d). Chiffres de `verify_seeds` mis à jour (9 commandes, 8 comptées en statistiques, stock de la veste 19) parce que la démonstration contient maintenant plus de commandes.

### Limites connues à ce stade

- Aucune page, aucun e-mail, aucune action d'administration : ce sont les sous-étapes 2b à 2d. Un retour ne peut être créé que par `orders.returns.create_return_request` (shell, seed).
- Le drapeau « non retournable » est lu **en direct** sur le produit (il n'est pas figé sur la ligne) : le décocher rouvre les retours des commandes passées.
- ~~Les retours ne sont pas encore déduits des statistiques ni de la garde-robe~~ : fait en 2b (voir ci-dessous).
- Rien de ceci n'est un avis juridique : droit de rétractation et retours (lois 09-03 / 18-09) à faire valider par un juriste (texte rédigé en 2e, voir plus bas : toujours à valider).

### Sous-étape 2b — transitions, effets, e-mails, statistiques

Archive : `nayra_backend_23_2b.zip`. Aucune migration (les modèles de 2a suffisent) ; aucune page ni action d'administration (2c, 2d).

**Fonctions de transition** (`orders/returns.py`) — une par décision, la seule voie d'écriture du statut : `approve_return(retour, utilisateur, note="")`, `reject_return(retour, utilisateur, note)` (note **obligatoire**, depuis « Demandé » ou « Reçu »), `mark_received(retour, utilisateur, {article: état})` (un état **pour chaque** article, écrit avant le changement de statut), `record_refund(retour, utilisateur, method=, reference=, amount=None, paid_at=None)` (crée le `RefundRecord`, plafonné par l'estimation, puis clôt le retour) et `cancel_by_customer(retour)`. Chacune : verrouille la ligne (`select_for_update`), relit le statut en base (deux onglets / deux clics : la seconde action échoue en français, aucun second e-mail), horodate et signe, n'enregistre que ses champs (`update_fields`, piège P13) en passant par `ReturnRequest.save()` donc par la garde de BR-RET-06, et **ne touche jamais la commande** (BR-RET-12). Un refus après réception écrase la note et le décideur (le dernier mot compte).

**Effets** (`orders/signals.py`, déclenchés par le changement de statut, jamais par la vue) :
- **Reçu** → `restock_returned_items` : chaque article `should_restock` est « réclamé » par un `UPDATE … WHERE restocked_at IS NULL` avant d'ajouter la quantité au stock : une exécution rejouée ou concurrente ne compte qu'une fois (BR-RET-09).
- **Remboursé** → `mark_wardrobe_returned` : une entrée de garde-robe par unité remboursée, les plus anciennes non retournées de la ligne d'abord ; entrées conservées, réservations de retouche intactes ; une invitée ou un accessoire n'ont rien à marquer (BR-RET-11).
- **E-mails** (après commit, au contact figé du retour, **sans tenir compte** de `order_notifications_opt_in`, via `orders/notifications.py`) : demande (accusé cliente + alerte à l'administration et au Commercial, `reply_to` = la cliente), approuvé (la note du vérificateur = consigne de renvoi ; frais à notre / votre charge selon le motif), refusé (la note **telle quelle**), remboursement effectué (montant, mode, référence, date). Pas d'e-mail à la réception ni à l'annulation par la cliente. Aucun e-mail de statut de commande, jamais (BR-PAY-09).
- Cinq gabarits ajoutés (28 au total) et l'élément partagé `_return_lines` ; `EMAILS.md` à jour. Les liens des e-mails pointaient vers le suivi de la commande ; la 2c les a repointés vers `/retours/<ref>/` (voir plus bas).

**Statistiques** (`core/metrics.py`, page et CSV lisent le même `filtered_orders`) : le chiffre d'affaires et le chiffre d'affaires livré sont **nets** des remboursements enregistrés (le brut reste exposé : `gross_revenue`) ; le panier moyen reste calculé sur le brut ; un retour appartient à la période de sa **commande**, pas de la date du remboursement (les séries, les cartes et le CSV restent donc cohérents) ; nouvelles cartes « Retours » (demandes, à traiter, taux = commandes avec un retour vivant ou remboursé ÷ commandes non annulées) et « Remboursé » ; panneau « À traiter » : « Retours à traiter » ; CSV : colonnes « Retours » (demandes déposées, tous statuts) et « Remboursé (DA) » en fin de ligne. Les tableaux produit / catégorie restent bruts.

**Démonstration** : `seed_full` atteint maintenant chaque état par les vraies fonctions (stock de la robe remise en stock une fois, garde-robe de Sara marquée « Retournée », pas de remise en stock pour le défaut) ; les e-mails restent coupés pendant le semis, comme avant. Relancer le semis ne change rien.

**Vérifications** : signals **95 → 123** (transitions, double clic sur une instance périmée, stock une fois / jamais pour un défaut, garde-robe, commande intacte, invitée, transaction annulée, option de notification ignorée), emails **110 → 125** (28 gabarits, note verbatim et échappée, frais à la charge de qui, montant / mode / référence), admin **148 → 158** (net, cartes, taux, CSV et page sur le même ensemble, filtre qui exclut), seeds **97 → 101**, templates 410 (dix cartes de statistiques) ; models 155, utils 124, views 467, forms 181, urls 42 inchangés. `check` et `makemigrations --check` propres.

**Limites** : liens d'e-mail provisoires (voir plus haut) ; le CSV compte les demandes déposées alors que le taux de la page compte les commandes ; un retour ne peut encore être traité que par les fonctions (shell, seed) jusqu'à la 2d.

### Sous-étape 2c — pages de la cliente

Archive : `nayra_backend_23_2c.zip`. Aucune migration. Aucune règle de montant dans les vues : `build_return_pricing` est appelée par le formulaire (aperçu) et par `create_return_request`, donc l'aperçu et le montant figé sont identiques.

**Pages** (`orders/views.py`, fonctions seulement, PRG sur chaque changement d'état, CSRF, toast sur chaque changement) :
- `/commandes/<réf>/retour/` (`return_request`) : lignes et quantités (maximum = unités encore retournables), motif en cartes d'option, commentaire, photo facultative réservée au motif « défectueux » (même validateur que le justificatif de paiement). « Calculer le remboursement » est un second bouton d'envoi qui réaffiche la page avec l'estimation serveur (aucun AJAX) ; il précède « Envoyer la demande » dans le DOM, donc Entrée ne fait qu'un aperçu. Un fichier ne se conserve pas d'une page à l'autre : la page prévient de rejoindre la photo. Une commande inéligible renvoie vers son détail avec la phrase de `return_ineligibility`.
- `/retours/<réf>/confirmation/`, `/retours/` (connectée ; filtre de statut `?status=`, statut inconnu = tous, état vide), `/retours/<réf>/` (frise, note du personnel telle quelle, articles, remboursement une fois enregistré), `/retours/<réf>/annuler/` (POST ; Demandé ou Approuvé ; un double clic ou un onglet périmé affiche le message de `returns._locked`).
- **Accès** : propriétaire connectée, ou session qui a passé / retrouvé la commande (`can_access_order`). Toute autre personne reçoit **403**, référence inconnue comprise (rien n'est révélé), comme pour les réservations.
- **Frise** : `returns.return_timeline()` (états `done` / `current` / `pending` / `stopped` ; un retour refusé ou annulé n'affiche pas d'étapes à venir ; un refus après réception garde l'approbation et la réception).
- **Intégration** : bloc « Retour » du détail de commande (lien « Demander un retour » avec la date limite, ou la phrase d'inéligibilité) affiché seulement pour une commande **livrée** ou qui porte déjà un retour ; onglet « Retours » du compte (sept onglets) ; cartes partagées `orders/_return_card.html` et `_return_lines.html` ; badge issu du seul dictionnaire `RETURN_STATUS_BADGE_CLASSES`.
- **E-mails** : liens repointés vers `/retours/<réf>/`, boutons « Suivre mon retour » / « Voir mon retour ».
- **CSS** : section datée « Tranche 23 / 2c » à la fin de `pages.css` (lignes de retour, bloc retour, étape `stopped` de la frise).

**Vérifications** : views **467 → 518** (nouvelle section `returns`), forms **181 → 197**, urls **42 → 43**, templates **410 → 477** (HTML réel : sept états, frise, note verbatim, aperçu, PRG, aucun `style=`), signals 123, emails 125, models 155, seeds 101, utils 124, admin 158 inchangés ; `check` et `makemigrations --check` propres.

**Passe Chromium** (1280 et 390 px, polices et icônes servies en local) : demande avec aperçu, confirmation, liste, détail (demandé, remboursé), bloc de la commande et onglet « Retours » du compte, après une vraie soumission ; aucun débordement horizontal, aucune erreur de console ni réponse HTTP ≥ 400, aucun attribut `style`.

**Limites** : ~~pas de page 403 personnalisée~~ (faite en 2e : un invité qui ouvre le lien d'un e-mail depuis un autre appareil voit la page 403 NAYRA et peut retrouver sa commande) ; Safari réel et lecteur d'écran non testés.

### Sous-étape 2d — administration

Archive : `nayra_backend_23_2d.zip`. Aucune migration. Aucune règle nouvelle : l'administration appelle les fonctions de `orders/returns.py`, donc le script, le shell, le jeu de démonstration et l'administration produisent les mêmes effets (stock, garde-robe, e-mails).

- **Fiche d'un retour** (`/admin/orders/returnrequest/<id>/change/`) : **consultation seule** (« Affichage de retour », pas de bouton « Enregistrer ») ; on ne modifie jamais un retour, on le fait avancer. Articles, remboursement (administrateur seulement) et boutons de décision selon le statut et le rôle.
- **Une page par décision** (`…/<id>/decision/<approve|reject|receive|refund>/`, formulaire puis Post-Redirect-Get) : un seul tableau `DECISIONS` dit libellé, statuts de départ, droit requis et formulaire ; la fiche, la liste et la page le lisent. **Approuver** (instructions de renvoi facultatives, envoyées telles quelles), **Refuser** (note obligatoire, depuis « Demandé » ou « Reçu »), **Marquer comme reçu** (un état pour chaque article), **Enregistrer le remboursement** (mode, référence obligatoire, montant par défaut et plafond = l'estimation figée, date, note interne). Un onglet périmé ou un double clic affiche le message français de `returns._locked`, sans second e-mail.
- **Actions de la liste** : les quatre décisions, **un retour à la fois** (elles redirigent vers la page de décision, car note, états et référence ne se saisissent pas en lot).
- **Rôles** : l'administrateur prend les quatre décisions ; le **Commercial** voit la liste et la fiche, ne peut que **marquer « reçu »**, ne voit pas le remboursement et ne supprime pas ; une URL forgée est refusée côté serveur. Chaque réception d'un Commercial envoie **un e-mail à l'administration** (`return_commercial_action_admin`, 29ᵉ gabarit ; `EMAILS.md` à jour). Groupe « Commercial » : + `view_returnrequest`, `change_returnrequest`, `view_returnitem` (additif, à chaque `migrate`).
- **Suppression** : super-utilisateur seulement ; un retour **remboursé** ne se supprime pas (remboursement protégé) ; un retour non remboursé se supprime et libère ses unités.
- **Corrigé au passage** : le gabarit de refus en lot des justificatifs utilisait l'ancien fil d'Ariane (`div.breadcrumbs`) ; Django 6.1 attend `ol.breadcrumbs` (sans quoi la barre n'était pas stylée). Les deux gabarits d'administration l'utilisent maintenant.
- Le panneau « À traiter » du tableau de bord comptait déjà « Retours à traiter » (2b).

**Vérifications** : admin **158 → 206** (section `returns`, 48 contrôles : droits par rôle, chaque décision et son e-mail unique, note obligatoire, plafond, référence, double clic, Commercial qui force une URL, alerte unique, stock une seule fois, commande intacte, suppression, aucun style en ligne), emails **125 → 127** (29 gabarits ; alerte du Commercial sur un retour), les autres scripts inchangés ; `check` et `makemigrations --check` propres. **Passe Chromium** (1280 et 390 px, administrateur et Commercial) : liste, fiche, pages approuver / refuser / recevoir / rembourser, et une vraie réception par le Commercial ; aucun débordement, aucune erreur de console.

**Limites** : ~~pas de page 403 personnalisée~~ (faite en 2e) ; Safari réel et lecteur d'écran non testés ; le style de l'administration reste celui de Django (thème NAYRA de l'en-tête uniquement).

### Sous-étape 2e — contenu et juridique

Archive : `nayra_backend_23_2e.zip`. Aucune migration, aucun modèle, aucune URL, aucune règle de gestion nouvelle : seulement des textes éditables, deux phrases de lien dans des gabarits existants et une règle de seed.

**⚠ Avis juridique : aucun.** La politique de retour (CGV article 8, FAQ) est une **hypothèse de travail alignée sur le comportement du site**. Le droit de la consommation algérien (lois 09-03 et 18-09 : rétractation, retours, garantie) **doit être validé par un juriste** avant la mise en ligne. La mention « Version provisoire — à faire valider » reste en tête des CGV et de la confidentialité tant que vous ne les modifiez pas dans l'administration.

- **CGV, article 8 « Retours, remboursements et réclamations »** (`content/legal_seed.py`) : 8.1 qui et quand (commande livrée, délai indiqué sur la commande, compte ou référence + e-mail) · 8.2 articles concernés / exclus (sur mesure, personnalisés, non retournables, déjà retournés) · 8.3 motifs, photo pour un défaut · 8.4 déroulement en cinq étapes, annulation tant que l'article n'est pas arrivé · 8.5 frais de renvoi à la charge de la cliente sauf motif imputable à l'entreprise (livraison d'origine remboursée au prorata) · 8.6 remboursement seul, **pas d'échange**, virement / CCP / BaridiMob / espèces en magasin avec une référence · 8.7 contrôle à réception, remise en vente seulement d'un article en bon état · 8.8 réclamations, droits légaux réservés.
- **Aucune durée en dur** (ni « 14 jours » ni autre) : le délai est un réglage modifiable (« Paramètres de paiement ») ; les textes disent « le délai de retour indiqué sur votre commande ». Si vous changez le comportement du site (délai, motifs, qui paie le renvoi), relisez l'article 8 et la FAQ : ce sont des textes, pas du code.
- **Confidentialité** : les demandes de retour (motif, commentaire, photo éventuelle) et les références de remboursement sont citées parmi les données collectées. Les sept champs de fusion (`{legal_name}`, `{trade_name}`, `{street}`, `{postal_code}`, `{city}`, `{wilaya}`, `{vat_number}`) sont inchangés ; `{trade_name}` est aussi utilisé dans l'article 8.
- **FAQ** : dix questions (`core/management/commands/_seed_data.py`, liste `FAQ`), sur les quatre catégories, en texte brut (la page affiche la réponse en un paragraphe, sans champs de fusion). **Dans `seed_full` seulement** : `seed_minimal` ne sème toujours aucune FAQ (décision de l'entreprise, étape 10) ; en production, saisissez ces questions dans l'administration (Contenu › Questions fréquentes) à partir du jeu de démonstration. Une question supprimée est recréée par `seed_full`, une réponse réécrite n'est pas écrasée.
- **Règle de seed nouvelle** (`ensure_legal_documents`) : une ligne légale **encore identique à une version antérieure des seeds** (brouillon jamais relu) est mise à jour vers le texte courant, avec la date ; une ligne réécrite en administration n'est **jamais** touchée ; relancer ne change plus rien. Sans cela, une base déjà semée aurait gardé l'ancien article 8 (« à compléter par le service juridique »). Les versions antérieures sont gardées dans `LEGACY_BODIES`.
- **Gabarits** : `orders/return_request.html` et le bloc « Retour » de `orders/order_detail.html` renvoient vers l'article 8 des CGV et vers `/aide/?q=retour` (recherche serveur, fonctionne sans JavaScript). Une règle CSS dans une nouvelle section datée de `core/static/css/pages.css` (liens soulignés dans `.form-help`, sinon ils se confondaient avec le texte).
- **Corrigé au passage** : `verify_templates.py` calculait « demain » en UTC alors que le site est en heure d'Alger (`Africa/Algiers`) : entre 23 h et minuit UTC le test d'essayage échouait (déjà vrai dans l'archive 2d). Il utilise maintenant `timezone.localdate()`.

**Vérifications** : seeds **101 → 122** (article 8 et ses huit sous-parties, remboursement seul, exclusions, frais de renvoi, remboursement manuel avec référence, aucune durée en dur, champs de fusion intacts, mention « à faire valider » conservée, français sans mot anglais, mise à jour d'un brouillon ancien / texte réécrit intact / idempotence, FAQ : dix questions sur quatre catégories, texte brut, recherche, restauration sans écraser) · templates **477 → 486** (`/aide/?q=retour` et JSON identiques, aucune durée en dur, article 8 rendu avec huit `<h3>` et cinq étapes, nom commercial fusionné, liens du bloc « Retour » et du formulaire). Les autres scripts : inchangés (155 / 124 / 518 / 197 / 123 / 43 / 206 / 127).

**Limites** : texte juridique non validé (voir ⚠) ; la FAQ est en texte brut (pas de lien dans une réponse) ; Safari réel et lecteur d'écran non testés.

**Page 403 personnalisée (ajoutée en 2e, à votre demande)** — `permission_denied_view` (`content/views.py`, `handler403` de `config/urls.py`) et `templates/content/403.html`. Texte fixe en français, dans la mise en page du site, avec les classes `nf-*` de la page 404 (aucun CSS ajouté) : bouton **« Retrouver ma commande »** (recherche invitée par référence + e-mail), puis « Me connecter » (avec `next` vers la page demandée) ou « Mon compte » si la personne est déjà connectée, « Aide sur les retours » (`/aide/?q=retour`) et « Nous écrire ». La page est **identique** pour une commande existante et une référence inconnue : elle ne révèle rien (la seule chose reprise est l'adresse que la visiteuse a elle-même demandée, dans `next`). Elle s'applique à **tous** les 403 du site, administration comprise (le texte parle de commande ou de retour : acceptable pour un 403 d'administration, qui reste rare). La page d'échec CSRF de Django (`403_csrf`) reste celle de Django. Après « Retrouver ma commande », l'invitée arrive sur le **détail de la commande** (pas sur la page de retour) : elle y trouve le bouton « Demander un retour » ou le suivi du retour.

**Vérifications** : urls **43 → 44** (`handler403` branché), templates **486 → 492** (statut 403, bouton et lien de connexion avec `next`, même base que le site, aucun style en ligne, aucun mot anglais, rien de dépendant de la commande visée, référence inconnue identique à une commande existante, connectée avec un autre compte). Chromium 1280 / 390 px : aucun débordement horizontal ; la seule ligne de console est le 403 du document lui-même.

## Déploiement sur Render (render.com)

Procédure complète : **`DEPLOY_RENDER.md`** (étapes, domaine, sauvegardes, mises à jour, dépannage, liste de mise en ligne). Fichiers : `render.yaml` (Blueprint), `render_build.sh`, `render_start.sh` ; `build.sh` reste le script des autres hébergeurs.

- **Architecture retenue** : un service web payant + un disque persistant (`/var/data`) qui porte la base SQLite **et** les fichiers envoyés ; une instance, un processus gunicorn à 4 threads. Raison : le disque n'existe que sur un service payant et seulement à l'exécution (**ni au build ni en pre-deploy**), donc `migrate`, `seed_minimal` et `build_image_variants` tournent dans `render_start.sh` ; le build ne fait que `pip install`, `collectstatic` et `check --deploy` (sur une base temporaire : Django ouvre la base pour certains contrôles et `/var/data` n'existe pas encore). Conséquences : quelques secondes d'indisponibilité à chaque déploiement, pas de mise à l'échelle horizontale.
- **Graine** : `render_start.sh` lit `NAYRA_SEED` (`minimal` par défaut, `full` dans `render.yaml` pour une démonstration). `full` lance `seed_full --force` et exige un `SEED_DEMO_PASSWORD` privé (le mot de passe public du dépôt est refusé) ; une valeur inconnue fait échouer le démarrage. `build.sh` (serveur classique) fait toujours `seed_minimal`. Voir `DEPLOY_RENDER.md` § 3 bis.
- **Photos de démonstration** : `core/management/commands/_photos.py`, appelé par `seed_full` (`--photos` ou `NAYRA_PHOTOS` : `none` par défaut, `auto`, `pexels`, `picsum`). Téléchargées une fois au semis (jamais depuis le navigateur), repli sur l'illustration locale à la moindre panne, service abandonné après trois échecs de suite, crédits dans les journaux. **Testé avec un réseau simulé uniquement** (le bac à sable ne joint ni Pexels ni Picsum) : 17 vérifications dans `verify_seeds.py` (122 → 149 avec Render, brotli et graine) et un semis complet simulé ; jamais exécuté contre les vrais services.
- **Changements de code** (hors Render sans effet) : `DJANGO_MEDIA_ROOT` (dossier des fichiers envoyés, défaut `media/`), `RENDER_EXTERNAL_HOSTNAME` ajouté aux hôtes autorisés (les sondes de santé de Render l'utilisent), `SITE_URL` vide prend `RENDER_EXTERNAL_URL`, `gunicorn` dans `requirements.txt`, `.env.example` complété.
- **Non couvert** : PostgreSQL (le projet ne gère que SQLite et MySQL/MariaDB), stockage objet des médias, plusieurs instances. Voir `DEPLOY_RENDER.md` § 10.
- **Vérifié** : `verify_seeds.py` 122 → **129** (scripts, `render.yaml`, réglages avec et sans Render) ; simulation locale complète (build sans disque, démarrage avec migrate + graine + administrateur créé, gunicorn, 301 vers HTTPS sans `X-Forwarded-Proto`, hôte inconnu refusé en 400, statiques, médias, page 403). **Jamais exécuté sur un vrai compte Render** : les points marqués ⚠ de `DEPLOY_RENDER.md` (région, version de Python, tarifs, libellés du tableau de bord) sont à confirmer.

### Fichiers privés sous /media/ (constat, non corrigé)

Vérifié en simulation (DEBUG=False) : un visiteur anonyme obtient **200** sur `/media/payment_proofs/<référence>/<fichier>` et `/media/return_photos/<référence>/<fichier>` (`Cache-Control: public, max-age=3600`). Ces dossiers contiennent des reçus de virement et des photos de retour ; `WhiteNoiseMediaMiddleware` sert tout `MEDIA_ROOT` sans distinction. Les références de commande et de retour étant séquentielles, l'adresse d'un fichier se devine si son nom l'est aussi. **Constat antérieur à la tranche 23** (les justificatifs existent depuis l'étape 6). Correctif proposé, non fait : exclure ces deux dossiers du service public, les servir par une vue qui exige d'être la propriétaire (ou le personnel) avec `Cache-Control: private, no-store`, et adapter les liens des pages commande / retour et de l'administration.
