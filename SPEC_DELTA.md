# SPEC_DELTA — écarts entre le code et les spécifications

Les trois fichiers de spécification (`nayra_functional_spec.md`, `nayra-ecommerce-minified.md`, `NAYRA_DESIGN_SYSTEM.md`) **ne sont pas modifiés**. Ce fichier liste, extension par extension, les passages qui ne décrivent plus le produit. Les numéros de section ont été **relus contre les fichiers** lors de la sous-étape 2a (ce qui était resté « à confirmer » après la tranche 1 est confirmé, avec les ajouts ci-dessous pour le mot de passe oublié).

## Extension — retours et remboursements (tranche 23, sous-étapes 2a à 2e)

Décisions : voir le tableau de `README.md` (« Extension — retours et remboursements »). La spécification fonctionnelle cible mise à jour est `nayra_functional_spec_v2.1.md`. Les numéros de section viennent des fichiers joints (relus pour cette extension).

| Fichier | Passage | Ce qui ne tient plus |
|---|---|---|
| Fonctionnelle | 1.4 périmètre | « customer self-service cancellation and returns » : les **retours et remboursements** passent dans le périmètre (l'annulation en libre-service reste hors périmètre). |
| Fonctionnelle | 2.3 plan du site | Nouveaux chemins (2c, **fait**) : `/commandes/<ref>/retour/`, `/retours/`, `/retours/<ref>/`. |
| Fonctionnelle | 3 domaines, 4.6 permissions | Nouveau domaine « Retours » ; nouvelles lignes de permissions (demander : cliente / invitée de la commande ; approuver, refuser, rembourser : administrateur ; recevoir : administrateur et Commercial). |
| Fonctionnelle | 6.11, 6.17 | Détail de commande : bloc « Retour » (lien « Demander un retour » ou phrase d'inéligibilité, seulement pour une commande livrée ou qui a déjà un retour) ; compte : onglet « Retours », donc sept onglets au lieu de six (2c, **fait**). |
| Fonctionnelle | 6.22 administration | Nouvel écran « Retours » et actions (2d) ; « Statistiques » exclut les montants remboursés (2b). |
| Fonctionnelle | 7.7 intégrité du stock | Le stock peut aussi être **restauré par un retour reçu en bon état** (hors motif « défaut »), une seule fois. |
| Fonctionnelle | 8.4, 8.8, 8.12 | `ReturnRequest`, `ReturnItem`, `RefundRecord` ; `WardrobeEntry.returned_at` ; `Product.is_returnable` ; `CheckoutSettings.return_window_days`. |
| Fonctionnelle | 9.5 conformité | « No return flow in the baseline » : il y en a un ; droit de rétractation et retours (09-03 / 18-09) toujours à valider par un juriste (2e : l'article 8 des CGV et les questions d'aide sont des hypothèses de travail, la mention « à faire valider » reste à l'écran). |
| Fonctionnelle | 9.4 pages légales (2e) | Les CGV portent la politique de retour (article 8, huit sous-parties) ; la confidentialité cite les demandes de retour et les références de remboursement. **Comportement de seed nouveau** : une ligne légale encore identique à une version antérieure des seeds est mise à jour vers le texte courant (une ligne réécrite en administration n'est jamais touchée). Les sept champs de fusion sont inchangés. |
| Fonctionnelle | 6.20 centre d'aide (2e) | Dix questions de retour réparties sur les quatre catégories, dans le jeu de démonstration (`seed_full`) ; `seed_minimal` ne sème toujours aucune FAQ (README, étape 10). Aucune durée en dur : le texte renvoie au délai affiché sur la commande. |
| Fonctionnelle | 6.11, 6.23 (2e) | Le formulaire de retour et le bloc « Retour » du détail de commande renvoient vers l'article 8 des CGV et vers `/aide/?q=retour`. Nouveau paragraphe 6.23.10. |
| Fonctionnelle | 9.6 (2e) | Nouvelle page **403** personnalisée (`handler403`, `content/403.html`) : « Retrouver ma commande », connexion avec retour (`next`) ou « Mon compte », aide sur les retours, contact ; identique pour une référence inconnue. Elle remplace la page 403 de Django pour tout le site (administration comprise). Plan du site 2.3 : ligne « Legal & Errors » complétée. |
| Fonctionnelle | 10.6, 10.7 messages | Quatre e-mails cliente (demande reçue, approuvée, refusée, remboursement) et une alerte au personnel (2b, **fait** : 28 gabarits au lieu de 23 dans `EMAILS.md`). |
| Fonctionnelle | **11.4 complétude** | « Exchange or return ❌ Parked » devient « Return and refund ✅ (échange ❌ Parked) ». |
| Fonctionnelle | **11.6 décisions ouvertes** | La ligne « Password reset, returns, loyalty… Not built » ne couvre plus les retours : reste « loyalty, gift packaging, confirmation calls, exchanges ». |
| Minifiée | **4 hors périmètre** | « Customer self-service cancellation, exchanges, returns and refunds (handled by staff outside the site) » : les **retours et remboursements** sont retirés de la liste ; échanges et annulation en libre-service y restent. |
| Minifiée | **9.2 matrice de permissions** | Trois lignes nouvelles : demander un retour (cliente, invitée de la commande) ; approuver / refuser / enregistrer un remboursement (administrateur) ; marquer « reçu » (administrateur, Commercial). |
| Minifiée | 10.2 modèles | `orders` : + `ReturnRequest`, `ReturnItem`, `RefundRecord` ; `catalog.Product.is_returnable` ; `core.CheckoutSettings.return_window_days` ; `accounts.WardrobeEntry.returned_at`. |
| Minifiée | 10.3 valeurs dérivées | + « Remboursement » = `prix × quantité × (sous-total − remise + TVA) / sous-total` (+ part de livraison pour un motif vendeur). |
| Minifiée | **13.4 commandes** | BR-ORD-02 (« après placement seuls statut, `payment_state` et suivi changent ») reste vraie : un retour **n'écrit jamais** dans la commande. BR-ORD-03 : le stock peut aussi remonter par un retour. Le paragraphe « Cancellation is an admin or Commercial action » reste vrai pour l'annulation. Nouvelle famille **BR-RET-01 à 12** (voir README). |
| Minifiée | **13.7 comptes et avis** | Aucun changement de règle ; BR-REV-02 (« Achat vérifié » = commande non annulée) inchangé : un article retourné reste « acheté » pour l'avis. |
| Minifiée | 13.8 notifications | + quatre événements de retour (jamais désactivables : c'est la transaction elle-même) et une alerte au personnel. |
| Minifiée | 14 rapports | « Statistiques » : revenu net des remboursements, nombre et taux de retours, total remboursé, CSV compris (2b, **fait**) : chiffre d'affaires et chiffre d'affaires livré nets ; panier moyen sur le brut ; un retour compte dans la période de sa commande ; deux colonnes CSV ajoutées (« Retours », « Remboursé (DA) ») ; le panneau « À traiter » gagne « Retours à traiter ». |
| Minifiée | **18 décisions ouvertes** | (3) « confirmation calls, returns, loyalty, gift packaging » : les retours sont **décidés** (échange et marqueur « Remboursé » sur la commande restent ouverts). |
| Minifiée | **Annexe B** | Ligne « Exchanges, returns, refunds » : **retours et remboursements livrés** (modèles `ReturnRequest`, `ReturnItem`, `RefundRecord`, délai, remise en stock) ; **échanges** restent parqués. |

**Précisions 2d** : la fiche admin d'un retour est en **consultation seule** (pas de bouton « Enregistrer ») : on décide par une page par décision, qui appelle la fonction de `orders.returns` ; les actions de la liste redirigent vers cette page (un retour à la fois : note, état des articles, référence ne se saisissent pas en lot). Un retour **remboursé ne se supprime pas** (le `RefundRecord` est protégé), alors que la spécification dit seulement « supprimer : administrateur » ; un retour non remboursé se supprime et libère ses unités. Le Commercial ne voit pas le remboursement (ni en ligne, ni en action) ; sa réception alerte l'administration par `return_commercial_action_admin` (29ᵉ gabarit, spéc. 10.7 : « order changed by a Commercial user » étendu aux retours). Le groupe gagne `view_returnrequest`, `change_returnrequest`, `view_returnitem` (`orders/apps.py`, additif).

**Précisions 2c** : un inconnu reçoit 403 (référence inconnue comprise) sur les pages de retour, alors que les pages de commande renvoient vers « Retrouver ma commande » ; l'aperçu du remboursement est un second bouton d'envoi (sans AJAX) ; la photo est à rejoindre après un aperçu ; les liens des e-mails de retour mènent à `/retours/<réf>/`.

**Précisions 2b** : refuser est permis depuis « Demandé » et depuis « Reçu » (article non conforme) ; la note d'un refus après réception remplace celle de l'approbation ; l'e-mail « approuvé » n'exige pas de note (texte de repli) ; aucun e-mail à la réception ni à l'annulation par la cliente.

**Écarts de forme par rapport à la demande initiale** : `payment_state` n'est pas étendu (pas de « Remboursé » sur la commande) ; le délai de retour est lu en direct dans `CheckoutSettings` (pas figé sur la commande) ; l'indicateur « non retournable » est lu en direct sur le produit.

## Extension — mot de passe oublié (tranche 23)

| Fichier | Passage | Ce qui ne tient plus |
|---|---|---|
| Fonctionnelle | 1.4 périmètre | « Mot de passe oublié » n'est plus hors périmètre. |
| Fonctionnelle | 6.18 connexion / inscription | La page de connexion porte le lien « Mot de passe oublié ? » ; quatre pages nouvelles (demande, envoyé, nouveau mot de passe, terminée) plus une page « lien non valable ». |
| Fonctionnelle | 6.17-6.18, plan du site 2.3 | Quatre chemins nouveaux : `/mot-de-passe-oublie/`, `/mot-de-passe-oublie/envoye/`, `/reinitialisation/<uidb64>/<jeton>/`, `/reinitialisation/terminee/`. |
| Fonctionnelle | e-mails (liste des gabarits) | 21 → 23 gabarits : `password_reset_customer`, `password_changed_customer` (voir `EMAILS.md`). |
| Fonctionnelle | **11.4 complétude** | « Reset a forgotten password ❌ Not in the baseline » devient ✅ (section 6.18). |
| Fonctionnelle | **11.6 décisions ouvertes** | La ligne « Password reset, returns, loyalty… Not built » ne couvre plus le mot de passe oublié. |
| Minifiée | 4 hors périmètre | « Password reset by e-mail (not in the baseline; see Open Decisions) » est retiré de la liste. |
| Minifiée | 18 décisions ouvertes | La décision (4) « password reset » est **tranchée** (livrée). |
| Minifiée | 13.7 comptes et avis | BR-ACC-02 / 03 inchangées ; le mot de passe oublié s'ajoute comme parcours (règles dans README). |
| Minifiée | Annexe B | « login by mobile, phone verification, password reset » : seul **password reset** est livré ; la connexion par mobile et la vérification du téléphone restent hors périmètre. |
| Minifiée | BR-ACC-03 | Règle inchangée, mais désormais appliquée à deux formulaires (inscription, réinitialisation) via un formulaire commun. |

**Règles nouvelles (BR-ACC-xx, à numéroter lors de la prochaine révision de la spécification)**
- Jeton signé, valable 1 h, à usage unique, caduc après une connexion ou un changement de mot de passe.
- Réponse identique que le compte existe ou non ; aucun e-mail pour un compte inconnu, inactif ou sans mot de passe utilisable.
- 5 demandes par heure et par e-mail, 5 par heure et par IP ; message de refus qui ne révèle rien.
- Changer le mot de passe déconnecte les autres sessions ; e-mail « mot de passe modifié » ; pas d'alerte au personnel.
- E-mails de sécurité : ignorent `order_notifications_opt_in`.
