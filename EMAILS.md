# Gabarits d'e-mail attendus (`templates/emails/<nom>.html`, étendent `emails/base_email.html`)

Contexte de marque ajouté à tous : `site_name`, `company`, `site_url`. Tous en français.

| Gabarit | Destinataire | Déclencheur | Contexte |
|---|---|---|---|
| `order_confirmation_customer` | cliente | commande créée | `order`, `items`, `track_url`, `payment_url`, `delivery_wilaya_name` |
| `order_confirmation_staff` | admin + Commercial | commande créée | idem + `admin_order_url` |
| `payment_instructions_customer` | cliente | commande par virement | `order`, `company`, `payment_url`, `admin_url` |
| `order_status_update_customer` | cliente | changement de statut | `order`, `track_url`, `carrier`, `tracking_number`, `current_stage`, `changes` |
| `shipment_update_customer` | cliente | suivi modifié (admin) | `order`, `lines`, `track_url`, `carrier`, `tracking_number`, `current_stage` |
| `payment_proof_received_customer` | cliente | justificatif téléversé | contexte paiement + `proof` |
| `payment_proof_admin` | admin seul | justificatif téléversé (fichier joint) | idem |
| `payment_confirmed_customer` | cliente | justificatif confirmé / carte payée | contexte paiement + `proof`, `track_url` |
| `payment_rejected_customer` | cliente | justificatif refusé (note du vérificateur dans `proof.review_note`) | contexte paiement + `proof` |
| `card_payment_incomplete_customer` | cliente | carte échouée / annulée / expirée | contexte paiement |
| `booking_received_customer` / `booking_received_staff` | cliente / personnel (+ magasin) | réservation créée | `booking`, `booking_type`, `booking_label`, `first_name`, `last_name`, `email`, `phone` (+ `admin_booking_url`) |
| `booking_status_update_customer` | cliente | statut de réservation modifié | idem |
| `contact_ack_customer` / `contact_alert_staff` | expéditrice / personnel | message de contact | `message` (+ `admin_url`) |
| `customer_registered_admin` | admin | inscription (vue) | `customer_name`, `customer_email`, `customer_url`, `user` |
| `customer_updated_admin` | admin | profil / préférences / adresses (vue) | `customer_*`, `section`, `changes[{label, old, new}]` |
| `cart_item_added_staff` | admin + Commercial | ajout au panier (vue, limité 15 min) | `item`, `is_guest`, `cart_items`, `cart_subtotal`, `cart_admin_url`, `customer_*` |
| `favorites_event_staff` | admin + Commercial | favoris (vue, limité 2 min) | `event`, `event_label`, `products`, `is_guest`, `cart_items`, `cart_subtotal`, `*_admin_url`, `customer_*` |
| `review_event_staff` | admin + Commercial | note déposée / modifiée / supprimée (vue) | `event`, `event_label`, `product`, `review`, `is_verified_purchase`, `changes`, `new_average`, `new_count`, `product_url`, `review_admin_url`, `customer_*` |
| `password_reset_customer` | cliente | « mot de passe oublié » (compte actif, mot de passe utilisable) | `first_name`, `reset_url` (SITE_URL + jeton), `valid_minutes` |
| `password_changed_customer` | cliente | réinitialisation réussie | `first_name` |
| `return_requested_customer` / `return_requested_staff` | cliente (adresse du contact) / admin + Commercial | demande de retour déposée | `return_request`, `order`, `items`, `return_url` (+ `admin_return_url`) |
| `return_approved_customer` | cliente | retour approuvé (la note = consigne de renvoi ; frais à qui selon le motif) | idem |
| `return_rejected_customer` | cliente | retour refusé (la note, telle quelle) | idem |
| `return_refunded_customer` | cliente | remboursement enregistré | idem + `refund` (montant, mode, référence, date) |
| `return_commercial_action_admin` | admin | un Commercial a marqué un retour « reçu » (admin) | `return_request`, `order`, `items`, `commercial`, `commercial_name`, `summary`, `admin_return_url` |
| `order_commercial_action_admin` | admin | action d'un Commercial (admin) | `order`, `commercial`, `commercial_name`, `summary`, `previous_status`, `previous_status_label`, `admin_order_url` |

## État

Les 29 gabarits et leurs 10 éléments partagés (`_button`, `_info_row`, `_title`, `_section_label`, `_lines`, `_cart_lines`, `_changes`,
`_tier_row`, `_transfer_details`, `_return_lines`) sont écrits, en français, dans `templates/emails/`. Chaque bouton répète son URL en clair (lisible dans la
version texte). La version texte est produite par `core.emails.html_to_text` (entités décodées, lignes vides écrasées). Vérification :
`python verify_emails.py`.

Les deux e-mails de sécurité du compte (`password_*`) ignorent `order_notifications_opt_in` et n'alertent jamais le personnel ; ils partent via `accounts.notifications` (après commit, hors du fil de la requête). Le lien est bâti sur `SITE_URL`, jamais sur l'en-tête `Host`.

Les cinq e-mails de retour ignorent `order_notifications_opt_in` (ils concernent l'argent de la cliente), partent après commit via `orders.notifications` et ne sont jamais envoyés à la réception ni à l'annulation par la cliente (la réception par un Commercial alerte seulement l'administration : `return_commercial_action_admin`). Leurs boutons mènent à la page du retour (`/retours/<réf>/`, « Suivre mon retour » / « Voir mon retour ») ; un invité qui l'ouvre depuis un autre appareil reçoit un 403 tant qu'il n'a pas retrouvé la commande (référence + e-mail).
