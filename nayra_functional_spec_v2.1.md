# Functional Specification

## NAYRA — Women's Fashion E-Commerce Platform for Algeria

### A Mini-Book Documenting the Storefront, Look Builder, Ordering, Booking and Customer Account Experience

---

> **Document Type:** Functional Specification
> **Prepared By:** Digital Commerce & Product Consulting
> **Audience:** Product Owners, Backend/Platform Engineering, QA, Customer Support, Store Operations
> **Status:** Draft for Review — Mirror Baseline **plus two deliberate extensions** (password reset, returns and refunds)
> **Version:** 2.1 (December 2026) — supersedes 2.0; changes are marked **[v2.1]**
> **Languages:** This document is in English. The product is entirely in French; French labels appear in « guillemets ».
> **Baseline:** NAYRA mirrors, function for function, an existing and verified ten-app Django platform sold in the motorcycle domain. Every journey below has a counterpart there, **except the two extensions marked [v2.1]** (password reset in 6.18.1; returns and refunds in 6.23), which are deliberate additions with no counterpart in the baseline. `SPEC_DELTA.md` in the code archive lists every passage of the three original specification files they supersede.

---

## Table of Contents

1. [Introduction and Purpose](#1-introduction-and-purpose)
2. [Platform Overview](#2-platform-overview)
3. [Core Domains of the Platform](#3-core-domains-of-the-platform)
4. [User Roles and Personas](#4-user-roles-and-personas)
5. [Global Navigation and Site-Wide Elements](#5-global-navigation-and-site-wide-elements)
6. [Main User Journeys and Operational Processes](#6-main-user-journeys-and-operational-processes)
7. [Cart, Pricing, Delivery, and Promotions Logic](#7-cart-pricing-delivery-and-promotions-logic)
8. [Functional Data Model](#8-functional-data-model)
9. [Content, Informational, and Compliance Pages](#9-content-informational-and-compliance-pages)
10. [Notifications, Feedback, and Micro-Interactions](#10-notifications-feedback-and-micro-interactions)
11. [Consistency, Completeness, and Practicality Review](#11-consistency-completeness-and-practicality-review)
12. [Glossary of Key Terms](#12-glossary-of-key-terms)

---

## 1. Introduction and Purpose

### 1.1 Context

NAYRA (working brand name) is a direct-to-consumer women's fashion retailer in Algeria selling clothing and accessories online, supported by physical stores. The platform is the customer-facing website through which a customer discovers pieces, compares them, composes a look, orders with delivery to any active wilaya, pays by card, by transfer with proof, or by manual order (cash on delivery), follows her parcel through a fixed shipment timeline, and books fittings and alterations in a store. It also includes the staff tools that run it: order handling, payment-proof review, the store booking queue and a statistics dashboard.

### 1.2 Purpose of This Document

This specification describes the catalog and commerce model, the customer and staff journeys, the pricing, delivery and promotion rules, the user roles, the data the platform manipulates, the legal surfaces it must expose, and a review of risks and open decisions. It describes **what** the platform does. Technology choices appear in the companion requirements document; visual rules appear in the design system.

### 1.3 Intended Audience

- **Product owners and brand stakeholders** defining the offer.
- **Backend and platform engineers** building catalog, cart, orders, bookings and payments.
- **QA engineers** deriving test cases (each numbered journey step is an acceptance criterion).
- **Customer service, Commercial staff and store staff** who operate the platform daily.

### 1.4 Scope

- Home, « À propos », « Journal »
- Shop (clothing), « Accessoires », product detail, reviews and ratings
- « Composer ma tenue » (Look Builder), « Comparer », « Favoris », search
- Cart, promo code, four-step checkout, order confirmation, payment page, tracking, invoice, guest lookup
- Account (profile, preferences, addresses, orders, favorites, wardrobe, **returns [v2.1]**)
- Stores, fitting bookings, alteration bookings, store-staff queue
- « Paiement échelonné » and « Protection NAYRA »
- Help center (FAQ), contact
- Login, registration, **forgotten-password reset [v2.1]**
- **Returns and refunds [v2.1]**: customer return request on a delivered order, staff decision, reception, manual refund record
- CGV, privacy policy, 404
- Administration, the Commercial limited view, « Statistiques »

Out of scope: manufacturing and purchasing, accounting or ERP, in-store point of sale, native apps, marketplace, sales outside Algeria, size-level stock, customer self-service cancellation, **exchanges (a return is refund-only) [v2.1]**, automatic card refunds through the payment provider, login by mobile and phone verification, Arabic interface (preference stored, translations later).

### 1.5 What This Document Is Not

It is not a style guide or a technical architecture document, and it is **not legal or tax advice**. Legal obligations referenced here must be validated by an Algerian lawyer and accountant against the official texts (Journal officiel) before launch.

---

## 2. Platform Overview

### 2.1 The Brand and Catalog

| Type | Categories (admin-editable, French) | Choices on the product |
|---|---|---|
| **Clothing** (« Vêtements ») | Robes, Ensembles, Hauts & chemisiers, Pantalons & jupes, Abayas & tenues pudiques, Tenues de fête | Color, size, customisation groups (e.g. « Doublure », « Longueur », « Broderie ») |
| **Accessories** (« Accessoires ») | Foulards & hijabs, Sacs, Chaussures, Bijoux, Ceintures | Color; size where relevant (shoes) |

Expected scale: up to about 500 active products. Typical illustrative prices before TVA: scarves from 900 DA, dresses 4 500–12 000 DA, festive outfits 18 000 DA and above.

Each product carries: category, price and optional old price (shown struck through), a merchandising badge (« Meilleure vente », « Nouveau », « Soldes », « Série limitée »), description, a bullet list of features, stock and low-stock threshold, a pre-order flag, colors, sizes, photos, a cached rating, specs (free key / value rows such as « Composition », « Coupe », « Longueur (cm) », « Matière », « Entretien », « Occasion »), related pieces and recommended accessories. Clothing may also carry a product film.

**Commercial calendar:** demand peaks around Ramadan, both Eids, the wedding season and September. Badges, the old price and the promo code are the levers; there is no scheduled-collection engine.

### 2.2 Implementation Baseline

NAYRA is built as the mirror of a **complete, running backend** with its templates. Everything listed here already exists in that baseline and is verified by scripted checks: real catalog, cart, favorites and compare records; real orders with write-once snapshots; real payment states; real bookings; real e-mails. No hardcoded catalog, no simulated submission, no browser-only collection.

### 2.3 Site Map

All public URLs are French.

| Area | Pages |
|---|---|
| Brand & Content | `/`, `/a-propos/`, `/journal/`, `/journal/<slug>/` |
| Catalog | `/boutique/`, `/accessoires/`, `/produits/<slug>/`, `/recherche/` |
| Style | `/composer-ma-tenue/`, `/composer-ma-tenue/<slug>/`, `/comparer/`, `/favoris/` |
| Commerce | `/panier/`, `/commande/coordonnees/`, `/commande/livraison/`, `/commande/paiement/`, `/commande/verification/` |
| Orders | `/commandes/`, `/commandes/suivi/` (guest lookup), `/commandes/<ref>/` (+ `confirmation/`, `suivi/`, `facture/`, `paiement/`, **`retour/` [v2.1]**) |
| Returns **[v2.1]** | `/retours/`, `/retours/<ref>/`, `/retours/<ref>/confirmation/` |
| Account | `/connexion/`, `/inscription/`, `/compte/`, **`/mot-de-passe-oublie/`, `/mot-de-passe-oublie/envoye/`, `/reinitialisation/<uidb64>/<token>/`, `/reinitialisation/terminee/` [v2.1]** |
| Stores & Services | `/magasins/`, `/reservations/essayage/`, `/reservations/retouches/`, `/reservations/file-magasin/` (staff) |
| Programs | `/paiement-echelonne/`, `/protection/` |
| Help | `/aide/`, `/contact/` |
| Legal & Errors | `/conditions-generales/`, `/confidentialite/`, 404, 403 **[v2.1]** |
| Administration | `/admin/` (including **« Retours » [v2.1]**), `/admin/statistiques/` |

---

## 3. Core Domains of the Platform

### 3.1 Catalog & Product Data
The master list of products with their colors, sizes, customisation options, photos, specs, reviews and relations. The sellable unit is the **product** (stock is held per product); a cart line records the chosen color, size and options.

### 3.2 Cart, Favorites & Compare
The **cart**, **favorites** and **compare list** are real records. A guest's is keyed to the browser session; a registered customer's is keyed to the account and follows her across devices. At login the guest's collections merge into the account's. **Recently viewed** (last 8 products) stays in the session only.

### 3.3 Look Builder
« Composer ma tenue » is a six-step guided build of one clothing piece with a live running total, ending in recommended accessories.

### 3.4 Checkout, Payment & Orders
A four-step checkout, three payment methods, a separate payment state, a six-stage shipment timeline, and an order lifecycle of four statuses.

### 3.5 Delivery
Delivery to any active wilaya by home delivery, express home delivery or stop desk, priced per wilaya with a fallback fee, free above a threshold, with TVA by destination.

### 3.6 Account & Wardrobe
Profile, preferences (three notification toggles and the interface language), saved addresses, order history, the customer's returns **[v2.1]** and **« Ma garde-robe »**, filled automatically when a registered customer buys a clothing piece (and marked « Retournée » when the piece is refunded **[v2.1]**).

### 3.7 Stores, Fittings & Alterations
A store directory, fitting bookings (« Essayage ») and alteration bookings (« Retouches ») with half-day slots, and a queue for store staff.

### 3.8 Programs
**« Paiement échelonné »** (term plans) and **« Protection NAYRA »** (tiered protection). Informational pages, also selectable at checkout and attached to the order.

### 3.9 Support, Search & Content
FAQ with live search, a contact form with department routing, product search with suggestions, journal and legal pages, all editable.

### 3.10 Administration & Reporting
Everything configurable is data: wilayas, shipping zones, checkout settings, company identity and sales account, time slots, languages, page copy, legal text. Orders, payment proofs, tracking and bookings are handled in the admin; « Statistiques » reports on orders.
### 3.11 Returns & Refunds [v2.1]
A customer asks to return pieces of a delivered order within a window; staff approve or reject, receive the parcel, and record a **manual** refund. A return **never edits the order**: it adds its own records (`ReturnRequest`, `ReturnItem`, `RefundRecord`). Refund only: there is no exchange. Detailed in 6.23.


---

## 4. User Roles and Personas

### 4.1 Guest Visitor
The majority of traffic, mostly on mobile and often arriving from Instagram, TikTok or Facebook. She can browse, build looks, use favorites and compare (session), order without an account, pay, track the order she placed in the same session, retrieve it later with reference + purchase e-mail, book a fitting or alteration, and use contact and help. She cannot post a review.

### 4.2 Registered Customer
Everything a guest can do, plus a persistent cart, favorites and compare, order history, wardrobe, saved addresses, preferences, and the right to post, edit and delete one review per product.

### 4.3 Store Staff (« Personnel de magasin »)
Sees and updates the fitting and alteration bookings of **her own store only**, from the booking queue.

### 4.4 Commercial (« Commercial »)
A staff member of the Commercial group. Works orders in the admin through a limited view: changes status, edits tracking, cancels orders. **Receives returns: marks a return « Reçu » and records the condition of each item [v2.1].** Does not see gateway fields, does not review payment proofs, **does not approve, reject or refund a return [v2.1]**, cannot delete orders. The administrator is alerted to what she changes.

### 4.5 Administrator
Full access: catalog, wilayas, shipping, settings, content, users, orders, payment-proof review, **return approval, rejection and refund records [v2.1]**, deletion, statistics.

### 4.6 Permission Summary

| Capability | Guest | Customer | Store Staff | Commercial | Admin |
|---|:---:|:---:|:---:|:---:|:---:|
| Browse, search, build looks, compare | ✅ | ✅ | ✅ | ✅ | ✅ |
| Order and track | ✅ | ✅ | ✅ | ✅ | ✅ |
| Order history, wardrobe, preferences | ❌ | ✅ own | — | — | ✅ |
| Post a review | ❌ | ✅ | ✅ | ✅ | ✅ |
| Book fitting / alteration | ✅ | ✅ | ✅ | ✅ | ✅ |
| Booking queue | ❌ | ❌ | ✅ own store | ❌ | ✅ all |
| Change order status / tracking / cancel | ❌ | ❌ | ❌ | ✅ | ✅ |
| Review payment proofs, delete orders | ❌ | ❌ | ❌ | ❌ | ✅ |
| **Request a return on a delivered order [v2.1]** | ✅ own order (session or reference + e-mail) | ✅ own | — | — | ✅ |
| **Mark a return « Reçu » [v2.1]** | ❌ | ❌ | ❌ | ✅ | ✅ |
| **Approve, reject, record a refund, delete a return [v2.1]** | ❌ | ❌ | ❌ | ❌ | ✅ |
| Catalog, settings, content, statistics | ❌ | ❌ | ❌ | partial (staff) | ✅ |

---

## 5. Global Navigation and Site-Wide Elements

### 5.1 Header and Mega-Menu
- Announcement bar: « Livraison dans les wilayas desservies · Paiement à la livraison disponible » (editable).
- Logo (brand name from company information); « Boutique » (mega menu: clothing categories, up to three featured pieces — those with a badge, newest first, topped up with the newest); « Accessoires »; « Composer ma tenue »; « Magasins »; « Aide ».
- Quick-access icons with counters: search, account, **favorites**, **compare**, cart. Counters are computed on the server for every request and hidden at zero.
- The header compresses after 60px of scroll. The active section is highlighted from the current route.

### 5.2 Mobile Navigation
A drawer below the fixed header with the same links and an accordion for categories, plus quick-access tiles for cart, favorites and compare.

### 5.3 Footer
Brand name, tagline and social links (Instagram, Facebook, YouTube, X from company information); « Boutique » column (accessory categories); « Aide » column; newsletter field (a client-side confirmation only — **nothing is stored**, as in the baseline); registered company identity and legal links.

### 5.4 Toast Notifications
Server messages (`success`, `error`, info) are shown as toasts: « Article ajouté à votre panier », « Ajouté à vos favoris », « Retiré de vos favoris », « Code promo appliqué », « Panier vidé ». Success toasts auto-dismiss after about 3 seconds; error toasts stay until dismissed.

**Functional rule:** any state-changing action must produce visible feedback. Silent state changes are defects.

### 5.5 Product Card (Shared Behavior)
- One partial serves every grid (home, shop, accessories, favorites, search).
- The card links to the product page; hearts and compare buttons are real form posts, not scripts.
- Shows badge, name, price (old price struck through), rating, availability class and a primary action.
- « Ajouter au panier » adds the piece with its **first color and first size** (the one-click default); a shopper who wants another choice uses « Voir ».
- Sold-out products stay visible with « Épuisé » and no add action.
- There is no quick-view modal: « Voir » opens the product page.

### 5.6 Help and Contact Access
A discreet « Besoin d'aide ? » link leads to the help center. There is no chat and no order-by-message channel.

---

## 6. Main User Journeys and Operational Processes

### 6.1 Browsing and Filtering the Clothing Shop
**Entry points:** navigation, mega menu, home tiles, campaign links.

1. The shop lists active clothing pieces (all matching results, no pagination).
2. Filters (a GET form that **auto-submits on every change**, so the page reloads with the filtered result): **Catégorie** (checkboxes), **Prix** (maximum, slider), **Longueur minimale** (radio: 90+, 110+, 130+ cm — read from the numeric spec « Longueur (cm) »), **Disponibilité** (« En stock » and « Précommande », both checked by default; « En stock » includes low stock), **Couleur** (swatches built from every color used on clothing).
3. Sort: « Nouveautés » (default, newest first), « Prix croissant », « Prix décroissant », « Mieux notés », « Plus longues ».
4. Filters live in the query string, so a filtered view can be shared and survives the back button.
5. « Réinitialiser les filtres » clears all. No result: empty state with that same action.

**Business rule:** AND across filter groups, OR within a group. Availability, color and length are evaluated in application code after the database has applied category and price.

### 6.2 Browsing Accessories
The same mechanics as a smaller mirror: category, maximum price, « En stock uniquement », and four sorts (no length filter, no color filter, no length sort).

### 6.3 Viewing a Product Page
One page serves both product types.

1. Gallery of product photos with thumbnails.
2. Name, rating (average of approved reviews, review count), price, old price, badge, availability.
3. Color swatches and, for sized products, size tiles; for clothing, one choice per customisation group with its price delta, the default preselected.
4. Quantity stepper (floor 1), « Ajouter au panier », « Acheter maintenant », favorites toggle, compare toggle (clothing). A required choice that is missing produces « Veuillez choisir une couleur / une taille. »
5. Delivery blurb stating the free-delivery threshold read from checkout settings.
6. Tabs: « Description », « Caractéristiques » (spec table), « Avis ». Clothing with a film shows it (uploaded file with poster, or YouTube / Vimeo embed).
7. « Vous aimerez aussi » (related pieces; if none is defined, other active products of the same type) and, for clothing, « Complétez la tenue » (recommended accessories).
8. « Récemment consultés » (last 8 distinct products, most recent first, current excluded).
9. A sticky purchase bar appears once the main buttons leave the screen.

### 6.4 Reviews and Ratings
1. Average, number of reviews, and a breakdown of share per star from 5 down to 1.
2. Each review: author, date, stars, title, text, and « Achat vérifié » when the author has a non-cancelled order containing the product.
3. **Posting requires an account.** One review per customer per product: submitting again **edits** it, so nobody stacks ratings. A bare star rating is a valid review; title and text are optional. Non-purchasers may review, unlabelled.
4. A customer may delete her own review.
5. Saving or deleting any review refreshes the product's cached rating and count (also when an admin hides or removes one), so cards, sorting and compare always agree.
6. Staff are alerted to every posted, changed and removed rating, with the product's new average.

### 6.5 Composing a Look (« Composer ma tenue »)
A six-step guided build; the number of customisation steps follows the chosen piece.

1. **« Choisissez votre pièce »** — any active clothing piece. Choosing one reloads the page with that piece's data (`/composer-ma-tenue/<slug>/`).
2. **« Choisissez votre couleur »**.
3. **« Choisissez votre taille »** (when the piece has sizes).
4. **One step per customisation group** (« Doublure », « Longueur », « Broderie »…), the default option preselected, at most one option per group.
5. **« Accessoires & coordonnés »** — the accessories recommended for that piece, as product cards, each added individually.
6. A **running total** (the only server round-trip on this page) updates after every choice: piece price, each option with a non-zero delta, each selected recommended accessory, total.
7. « Ajouter au panier » and « Acheter maintenant » post to the standard cart endpoint. The piece is **one cart line** (color, size, options). An accessory is its own cart line because it is its own product.

**Business rule:** the cart has no awareness that a line came from the Look Builder. Only recommended accessories of the chosen piece are priced into the total.

### 6.6 Comparing Pieces (« Comparer »)
1. Up to **4 clothing pieces** side by side: photo, name, price, rating, availability and every spec.
2. A piece is added or removed with a toggle on its card or page. A fifth is refused with « Vous pouvez comparer 4 pièces à la fois — retirez-en une. » The cap is enforced when adding.
3. « Tout effacer » empties the list.
4. The page defaults to the visitor's saved list. A shareable link may carry explicit ids (`?ids=`); ids beyond four are ignored.
5. Guest compare lists merge into the account's at login, still capped at four.

### 6.7 Managing Favorites (« Favoris »)
1. Hearts add and remove (real post, toast, counter update).
2. The page lists favorites with « Déplacer vers le panier » per item and « Tout déplacer vers le panier », and a remove action. Moving adds the piece with its first color and size.
3. Guest favorites merge into the account at login without a cap.

### 6.8 Managing the Cart
1. A line is identified by **product + color + size + sorted options**; adding the same combination increases quantity, any difference creates a separate line.
2. Each line: photo, name, color / size / priced-option rows, quantity stepper (floor 1), remove, line total. The heading counts **distinct lines**, not units.
3. The stepper and removal update the line, summary and header badge **in place** (one of the four AJAX uses); removing the last line reloads to the empty state.
4. Promo code field: a valid code shows the discount line and the new total in place; an invalid one shows the error toast « Ce code promo n'est pas valide. » and changes nothing else. There is no control to remove an applied code in the page.
5. « Vider le panier » empties the cart (a normal post).
6. Summary: subtotal, discount, shipping (« Calculée selon votre wilaya » until chosen), TVA, total.
7. A product that has been deactivated, or whose stock is now too low, is caught at checkout validation.

### 6.9 Checkout
Guest checkout is allowed. Progress is kept in the session; each step is its own page and a later step cannot be opened before the earlier one is complete.

1. **« Coordonnées »** — first name, last name, e-mail, phone, all required. Signed-in customers are pre-filled.
2. **« Livraison »** — street, commune / city, 5-digit postal code, wilaya (code and name, active wilayas only); the first two digits of the postal code must be the wilaya code. Then exactly one method, each showing its fee and the wilaya's delivery estimate: « À domicile », « Livraison express » (home plus surcharge), « Retrait en agence (stop desk) ». The persistent summary shows a note — « Livraison et TVA calculées une fois l'adresse et le mode choisis » — until this step is done.
3. **« Paiement »** — exactly one of:
   - **« Carte CIB / Edahabia »** through Chargily Pay's hosted page. Shown greyed out with the configured note while card payments are switched off, and also refused server-side.
   - **« BaridiMob / CCP / Virement »**: transfer to the sales account, then upload of the receipt. Hidden until a RIP or CCP number is configured.
   - **« Commande manuelle (paiement à la livraison / virement) »**: the default; confirmed by e-mail with the details.
   Also here: an optional installment plan (card only; plans are hidden while cards are off), an optional protection tier, and a « Mémoriser ce mode de paiement » checkbox (checked by default; no card data is ever captured).
4. **« Vérification »** — the entered contact and address, the chosen method, the lines with their options, and the full breakdown (subtotal, discount, shipping, TVA, total); « Modifier » links to each step; « Valider la commande ».

**At validation** the server re-checks every line: product active, stock sufficient, and unit price equal to what Vérification showed. Any problem stops placement, creates nothing, and is explained per line. On success the order, its line snapshots and its six-stage timeline are created in one transaction, stock is decremented, the cart is emptied, and the customer lands on the confirmation page (Post-Redirect-Get). A repeated visit to checkout then bounces to the empty cart.

### 6.10 Order Confirmation and Payment Follow-Up
- **Confirmation page** (`/commandes/<ref>/confirmation/`): reference, status badge, lines, totals, tracking timeline preview, next steps by method.
- **Manual order:** « Nous vous contacterons pour confirmer la livraison et le paiement. » The details arrive by e-mail. No payment state work is required (`not_required`).
- **CIB / Edahabia:** the customer is sent straight to Chargily. The payment page shows « Payer maintenant » or, after a failure, « Réessayer ». A live unfinished checkout is **resumed**, not recreated. Returning from Chargily shows a transient banner only; the order becomes « Paiement confirmé » **only** when the signed webhook arrives. A failed, canceled or expired checkout e-mails the customer and re-opens retry. If Chargily is unreachable the order is kept and the page offers retry.
- **BaridiMob / CCP:** the payment page shows the sales account (holder, bank, RIP, CCP, note) and an upload form (PDF, JPG, PNG or WEBP, up to 10 MB) with amount transferred, transaction reference and an optional message. After upload the order is « Justificatif en cours de vérification » and the form closes. An administrator confirms or rejects; a rejection shows the reviewer's note and **re-opens upload**; the earlier proofs stay listed.
- The same payment page serves both online methods and redirects any other order to its detail.

### 6.11 Tracking, Invoice and Guest Lookup
1. **Order list** (`/commandes/`, login required): newest first, status filter buttons « Toutes », « En traitement », « Expédiées », « Livrées », « Annulées », each card with reference, date, lines, total and badge.
2. **Order detail**: lines with options, the full breakdown (subtotal, discount, shipping, TVA, total), delivery address, payment method and state, actions to pay if payment is outstanding, links to tracking and invoice, **the state of any return and, while the order is eligible, « Demander un retour » [v2.1]**. « Commander à nouveau » is not implemented (demo only in the baseline).
3. **Tracking**: always the six stages — « Commande passée », « En préparation », « Contrôle qualité », « Expédiée », « En cours de livraison », « Livrée ». A stage is done when ticked or when its date is not in the future; the first not-yet-done stage is « en cours ». Carrier and tracking number appear once present; otherwise « Les informations du transporteur seront disponibles à l'expédition. » Staff may add a note to a stage, shown here and in the update e-mail.
4. **Invoice**: a printable page with the company's legal name, RC, NIF / TVA number, address, the breakdown, and the configured footer note; print styles hide navigation.
5. **Access:** the owner, or the guest session that placed the order. Anyone else is sent to **« Retrouver ma commande »**, which takes the reference and the purchase e-mail (a mismatch gives one generic message) and grants the session access.

### 6.12 Booking a Fitting (« Essayage »)
1. Piece (clothing, with its price), store, date (from tomorrow), half-day slot (from the admin-defined slots), first name, last name, e-mail, phone, usual size, and the mandatory acknowledgment of the fitting terms. Signed-in customers are pre-filled.
2. A date today or earlier, a missing acknowledgment, or a slot already requested or confirmed at that store and date give a form error — never a server error.
3. Success redirects to the booking's own confirmation page (Post-Redirect-Get) with status « Demandé ». The customer and the staff are e-mailed.
4. The confirmation page is visible only to its owner, the session that created it, or that store's staff (everyone else gets 403).

### 6.13 Booking Alterations (« Retouches »)
1. Tier cards from the data: « Ourlet », « Ajustement de taille », « Retouche complète » with price and description; selecting a card fills the required hidden tier field.
2. Piece, store, date, slot, contact details. A signed-in customer with wardrobe entries sees « Depuis ma garde-robe »; the entry must belong to her. A guest cannot book against a wardrobe entry.
3. The same validation, confirmation and e-mails as 6.12.
4. When staff mark an alteration **completed** and it is linked to a wardrobe entry, that entry's « Entretien conseillé » date moves out by the tier's interval (12 months for hem and fit, 24 for the full alteration, configurable defaults).

### 6.14 Finding a Store (« Magasins »)
Cards with name, address (one full line), wilaya, phone, hours and « Itinéraire » (a maps link built from the address line). Search by name, city, address or wilaya (a normal GET form; Enter submits). Map pins are placed from coordinates on a fixed map image using an Algeria-framed formula (Appendix in the requirements, Section 17). The map headline shows the **total** active store count regardless of the search. Empty result: message and « Voir tous les magasins ». Only active stores appear.

### 6.15 Installment Plans (« Paiement échelonné »)
Cards per active plan (term in months, rate, description, a « sans apport » badge when applicable, a « Le plus populaire » mark on the featured one), a calculator (piece, down payment, term) computed in the browser from data embedded in the page, « How it works » copy and a three-question FAQ. « Faire une demande » is informational. A plan is attached to an order at checkout only with the card method; it does not change the total. The headline rate and the « 0 % » claim come from the plan's real rate.

### 6.16 Protection Tiers (« Protection NAYRA »)
Cards per active tier (name, price, included features as checkmark lines, excess when set, a featured mark), a one-line summary under each price, and four feature tiles. A tier may be attached at checkout; it does not change the total.

### 6.17 Managing the Account
Tabs: « Aperçu » (recent orders — the latest three — and a quick summary), « Ma garde-robe », « Commandes », **« Retours » [v2.1]**, « Favoris », « Adresses », « Préférences ».

- **Profile:** name, e-mail (unique), phone, date of birth.
- **Preferences:** order notifications (default on), product news (default on), promotional offers (default off), interface language (from the active languages).
- **Addresses:** add, edit, delete; one default at a time; same postal-code rule as checkout. Failed updates redirect back with a generic « Veuillez corriger les erreurs » toast.
- **Wardrobe:** one card per owned piece with its **piece code**, guarantee state (« Garantie active » / « Garantie expirée »), « Entretien conseillé » date (or « Aucun entretien prévu »), and a « Réserver une retouche » link that pre-selects the entry. **A piece whose return was refunded stays listed, marked « Retournée » [v2.1]; its alteration bookings are kept.**

### 6.18 Signing In and Registering
Registration: full name, e-mail (unique), password with live strength criteria (at least 8 characters, an uppercase letter, a digit and a special character — every unmet criterion listed together), confirmation, optional « Recevoir les nouveautés » (default **off**). Login by e-mail and password, optional « Rester connecté », and a « Mot de passe oublié ? » link **[v2.1]**. Wrong credentials give one generic message. On login or registration the guest cart, favorites and compare list are merged into the account. Protected pages send an anonymous visitor to the login page and back.

### 6.18.1 Resetting a Forgotten Password [v2.1]
A deliberate extension of the baseline (which had no reset). Function views on Django's token generator; no account can be discovered through it.

1. « Mot de passe oublié ? » on the login page opens `/mot-de-passe-oublie/`, which asks for an e-mail address only.
2. The answer is **identical** whether the address belongs to an account or not: a redirect to the same page (« Consultez votre boîte de réception. ») and the same message. An inactive account and an account with no usable password get the same answer and **no e-mail**.
3. Requests are limited to **5 per hour per e-mail and 5 per hour per IP**, counted whether or not the account exists; the refusal wording is the same in every case and reveals nothing.
4. The e-mail carries a link `/reinitialisation/<uidb64>/<token>/`. The token expires after **1 hour**, works **once**, and is void after a login or a password change in between.
5. The new-password form applies the **same rule and the same live criteria as registration** (BR-ACC-03: 8+ characters, an uppercase letter, a digit and a special character, every unmet criterion listed together). Saving logs out **all other sessions**, sends a « Mot de passe modifié » e-mail, and lands on `/reinitialisation/terminee/` — the customer is **not** signed in automatically.
6. A stale, used or malformed link shows a page with one recovery action (ask for a new link), never an error page.

Both e-mails ignore the order-notification opt-out (they are security messages); no staff alert is sent. Mobile-number login and phone verification remain out of scope.

### 6.19 Searching
A substring match on name, category name and description across both types (case-insensitive), narrowed by « Tout / Vêtements / Accessoires » pills. Typing shows up to eight suggestions (the second AJAX use); pressing Enter loads the result grid. Empty query shows no results; an empty result offers the shop.

### 6.20 Getting Support
- **Help center:** four FAQ categories with counts and icons, category tiles that scroll to their section, and a live search (third AJAX use) that agrees with the plain `?q=` result. The embedded contact form asks name, e-mail, subject and message and files the message under « Support ».
- **Contact page:** department tabs « Ventes », « Support » (default), « Presse », « Partenariats »; full name, e-mail, subject, message. Both forms store a real message, notify staff, and redirect (Post-Redirect-Get) with a confirmation toast. Department mailboxes, hours and response note are editable copy; the company's address and numbers come from company information.

### 6.21 Store Staff Queue
`/reservations/file-magasin/` lists the fittings and alterations of the staff member's store, newest first, each with status badge and the actions available. Each action is its own form: confirm, complete, cancel. A booking of another store is a 404 and unchanged. Anonymous visitors go to login; customers get 403.

### 6.22 Working Orders and Reading Statistics (Admin)
1. The order page shows reference, status, customer, delivery, payment (method, state, financing and protection), the pricing snapshot, and inlines for lines, tracking and payment proofs. Orders cannot be added.
2. **Tracking edit:** tick stages, set date and time, carrier, tracking number and note. A ticked stage without a date is stamped now; un-ticking removes its date. The order status then **follows the latest reached stage** unless a status was set by hand in the same save; a cancelled order is never revived. The customer receives one e-mail covering the tracking changes and any status change.
3. **Cancel** (single or bulk action): status becomes « Annulée », the cancellation time is stamped, stock is restored once, the customer is e-mailed.
4. **Proof review** (admin only): confirm or reject in bulk or one by one; the list shows whether the declared amount equals the order total; decisions e-mail the customer and move `payment_state`.
5. **Commercial view:** gateway fields and proofs are hidden; status or tracking changes alert the administrator with what changed. **Returns: the Commercial user sees the returns list and can only mark an approved return « Reçu » with each item's condition [v2.1]. **[v2.1]** In the admin a return record is **view-only**: every decision is its own page (form, then Post-Redirect-Get) that calls the same transition function as the shell and the seed. The Administrator sees « Approuver », « Refuser », « Marquer comme reçu » and « Enregistrer le remboursement » on the record and as list actions (one return at a time); the Commercial sees only « Marquer comme reçu », cannot see the refund, and every reception alerts the administrator in one e-mail. Only a superuser deletes a return, and a refunded return cannot be deleted (its refund record is protected).**
6. **« Statistiques »:** filters (period presets and custom dates, grouping, status, payment method and state, delivery method, wilaya, product type, category, registered / guest), KPIs with change against the previous period, bar charts, breakdown tables, an operations panel (orders awaiting fulfilment, proofs to review, open carts and their value, low stock) and a CSV export of exactly the filtered orders. **[v2.1]** Revenue and delivered revenue are **net of recorded refunds** (the average basket stays on the gross order value); a return counts in the period of its **order**, so charts, cards and CSV read the same filtered set; the page adds « Retours » (requests, still to process, rate = orders with a live or refunded return ÷ non-cancelled orders) and « Remboursé » cards, the CSV adds « Retours » and « Remboursé (DA) » columns, and the operations panel adds « Retours à traiter ».


### 6.23 Returns and Refunds [v2.1]
A deliberate extension of the baseline (which parked returns). Resolution is a **refund only**; there is no exchange. The return policy text is editable data (FAQ, CGV), and the legal framework (consumer law 09-03 / 18-09: withdrawal and returns) **must be validated by a lawyer before launch** — nothing here is legal advice.

**6.23.1 Who can start a return.** The owner of the order, signed in, from her order page; or a guest through the session that placed the order, or after retrieving it with reference + purchase e-mail (the same access check as the order itself). Anyone else gets 403 (as for bookings), an unknown reference included — nothing is revealed. **[v2.1]** The same rule applies to the confirmation, detail and cancel pages under `/retours/<ref>/`; `/retours/` needs a signed-in account.

**6.23.2 Eligible orders and window.** Only **delivered** orders. The window is **14 days after the « Livrée » stage date** (editable in checkout settings, 1–90 days); the last day is included. A delivered order whose stage has no date counts from its last update. A cancelled, processing or shipped order offers no return, and the page says why.

**6.23.3 Eligible items.** Any clothing or accessory line, **except**: lines with a **priced customisation option** (made to measure), and products flagged « non retournable » by the administrator. A line can be returned in whole or in part; a unit belongs to **at most one live return** — requested, approved, received and refunded returns use up their units, rejected and cancelled returns release them.

**6.23.4 The request.** On `/commandes/<ref>/retour/`: pick lines and quantities (never above the remaining units), one reason from a fixed list — « La taille ne convient pas », « Article défectueux ou abîmé », « Ne correspond pas à la description », « J'ai changé d'avis », « Autre motif » — an optional comment, and, for « défectueux », an optional photo (same rules as a payment proof: PDF, JPG, PNG or WEBP, 10 MB). The page previews the refundable amount with the same function that records it: **[v2.1]** a second button, « Calculer le remboursement », redisplays the page with the server-side estimate (no AJAX); it comes before « Envoyer la demande » so that pressing Enter only previews, and an attached photo must be attached again after a preview. Submitting redirects (Post-Redirect-Get) to a confirmation page with the reference `RET-{YYYY}-{NNNN}`, status « Demandé », and a toast. The customer and the staff are e-mailed. The contact is copied from the order and never changes afterwards.

**6.23.5 Statuses.** Moves only forward; « Refusé », « Annulé » and « Remboursé » are final.

| Status | French label | Badge (reuses the four order classes through one explicit mapping) | Who moves it |
|---|---|---|---|
| `requested` | « Demandé » | `.processing` | — (created by the customer) |
| `approved` | « Approuvé » | `.shipped` | Administrator, with return instructions in the note |
| `received` | « Reçu » | `.shipped` | Administrator or Commercial, recording each item's condition |
| `refunded` | « Remboursé » | `.delivered` | Administrator, by recording the refund |
| `rejected` | « Refusé » | `.cancelled` | Administrator, **note required**, shown verbatim to the customer |
| `cancelled` | « Annulé » | `.cancelled` | The customer, before reception (requested or approved) |

Allowed moves: requested → approved / rejected / cancelled; approved → received / cancelled; received → refunded / rejected (goods not as declared). **[v2.1]** Each decision is one function that locks the return, re-reads its status (a second click or a stale tab fails with a French message and sends nothing) and writes only its own fields; a rejection after reception replaces the approval note. The detail page shows the timeline (a rejected or cancelled return shows no upcoming steps), the reviewer's note verbatim (« Instructions de renvoi » or « Motif du refus »), the items and the refund once recorded; the customer can cancel while the return is requested or approved. **[v2.1]** `/retours/` lists the signed-in customer's returns with a status filter and an empty state; the order page shows a « Retour » block only for a delivered order or one that already has a return; the account page has a « Retours » tab.

**6.23.6 Refund amount** (one function for the preview, the request and the refund ceiling).
- **Items:** the price paid for the returned units, including their share of the promo discount and of TVA: `unit price × quantity × (subtotal − discount + TVA) / subtotal`, rounded to two decimals (half up).
- **Original shipping:** refunded **only for a seller-side reason** (« défectueux », « ne correspond pas »), in proportion to the value returned; never more than the shipping paid. For any other reason the customer bears the return shipping and gets no shipping back.
- **Ceiling:** never above what was paid, taking earlier live returns of the same order into account; the refund record cannot exceed the estimate.
- *Example* (the order of 7.5: dress 6 900 DA + 2 scarves at 1 500 DA, code −10 %, shipping 800 DA, TVA 1 692,90 DA, total 11 402,90 DA): returning the dress for size = **7 389,90 DA**; for a defect = 7 389,90 + 800 × 6 900 / 9 900 = **7 947,48 DA**; the whole order for a defect or description error = **11 402,90 DA**.

**6.23.7 Refund payment.** Manual only: bank transfer, CCP / BaridiMob or cash at a store, made outside the site and recorded by the administrator **with a reference**, only for a « Reçu » return; one refund record per return. A refund through the card provider's API is a possible later extension. The order's prices, lines, contact, status and payment state are **never edited** by a return.

**6.23.8 Stock and wardrobe.** On reception, each item is marked « Reçu en bon état » or « Abîmé ou non conforme ». Stock is restored **once, only for an item received in good condition and not returned for a defect**, never automatically before reception. When the return is refunded, the matching wardrobe entry is marked « Retournée » and kept; its alteration bookings stay. **[v2.1]** One entry per refunded unit, the oldest unreturned entries of that line first; a guest or an accessory has none to mark.

**6.23.9 Messages and reporting.** Customer e-mails (never opt-out: they are the transaction): request received, approved (with the return instructions), rejected (with the reviewer's note), refund sent. Staff alert on every new request. **[v2.1]** Each e-mail's button opens `/retours/<ref>/`. « Statistiques » excludes refunded amounts from revenue and reports returns count, rate and refunded total (CSV included).

**6.23.10 Policy wording [v2.1].** The return policy is **editable data**, restored by the seed commands (see 9.4): CGV article 8 « Retours, remboursements et réclamations » (eligibility and window, excluded items, reasons, steps, who pays return shipping by reason, refund-only with no exchange, manual refund with a reference, inspection before restock, guest access by reference + e-mail) and ten help-centre questions across the four categories (demo seed only). The texts **never hard-code the window**: it is an editable setting, so they point to « le délai de retour indiqué sur votre commande » and the deadline shown on the order and on the request page. The request page and the order-detail « Retour » block link to CGV article 8 and to the help centre filtered on « retour » (`/aide/?q=retour`). Nothing here is legal advice; the draft notice « à faire valider » stays on the CGV until a lawyer has validated them (9.5).

---

## 7. Cart, Pricing, Delivery, and Promotions Logic

### 7.1 Currency and Price Presentation
All amounts are in Algerian dinars, stored with two decimals and shown as « 6 900 DA » (whole amounts without decimals, otherwise « 1 692,90 DA »). The currency symbol follows company information. **Catalog prices are shown before TVA**; TVA is added at checkout and shown as its own line. Every fee is visible before validation.

### 7.2 Line and Subtotal
Unit price = product price + the price delta of every selected option. Line total = unit price × quantity. Subtotal = sum of line totals. Always computed live from the current product price; never stored on the cart.

### 7.3 Delivery Fees
1. Delivery is offered to every **active** wilaya. The list is data (« Wilayas »); withdrawing one hides it from every dropdown while old orders keep resolving its name.
2. **Free** when the subtotal reaches the free-shipping threshold (editable; NAYRA default 15 000 DA).
3. Otherwise the fee is the wilaya's **shipping zone** home fee; a wilaya with no zone uses the standard fee from checkout settings (default 800 DA).
4. **Express** adds the express surcharge (default 700 DA) on top. It is never added to a free order.
5. **Stop desk** (collection at the carrier's agency) uses the zone's desk fee when one is set, otherwise the home fee. The fee shown on the Livraison step is the fee charged.
6. Each zone carries a delivery-day range, shown as the estimate (« 2-5 jours »); a wilaya without a zone shows « Estimée à la confirmation ».
7. All fees are configuration data; no amount is hardcoded.

### 7.4 Discounts and Promo Codes
- A code is a **percentage** (above 0, at most 100) with a validity window and a minimum order value. It is stored upper-case, unique.
- It applies only while active, inside its window, and while the subtotal reaches the minimum; otherwise the discount is zero.
- Applied on the cart, the code is kept on the session and honoured at checkout; a code deactivated meanwhile is dropped silently.
- One code at a time; there is no stacking, no per-category rule, no usage cap, no free-delivery code.
- Discount = subtotal × percent ÷ 100, rounded to two decimals.

### 7.5 Order Total

**Total = Subtotal − Discount + Shipping + TVA**

| Example line | Amount |
|---|---:|
| Robe (1 × 6 900) + foulards (2 × 1 500) | 9 900,00 DA |
| Code −10 % | −990,00 DA |
| Delivery, standard (no zone for the wilaya) | +800,00 DA |
| TVA 19 % on (9 900 − 990) | +1 692,90 DA |
| **Total** | **11 402,90 DA** |

With express delivery the total is 12 102,90 DA. At a subtotal of 20 000 DA with no code: shipping 0, TVA 3 800, total 23 800 DA.

### 7.6 TVA
TVA is **added** to the discounted subtotal and stored on the order. The rate is the destination wilaya's active TVA rate, otherwise the company default (19 %). In practice one national rate applies and the table stays empty; a row exists only for a wilaya with statutory relief. Shipping is not subject to TVA in this model.

### 7.7 Stock Integrity
- Stock is held **per product** and never negative.
- It is decremented when each order line is created (floored at zero) and restored once when the order is cancelled, or deleted while still « En traitement ». **[v2.1]** It is also restored, once per returned item, when a return is received in good condition and its reason is not « défectueux » (6.23.8).
- Placement is refused if stock is insufficient, unless the product is flagged pre-order.
- Availability is derived, never stored: sold out at zero; low at or below the threshold; pre-order when flagged; otherwise in stock.
- Limitation inherited from the baseline: a size cannot be sold out on its own.

### 7.8 Payment States

| `payment_state` | French label | Meaning |
|---|---|---|
| `not_required` | « Aucun paiement en ligne » | Manual order; settled outside the site |
| `awaiting_proof` | « Justificatif attendu » | Transfer chosen; nothing uploaded |
| `under_review` | « Justificatif en cours de vérification » | A proof is waiting for an administrator |
| `pending` | « Paiement par carte en attente » | Chargily checkout open |
| `confirmed` | « Paiement confirmé » | Webhook paid, or proof accepted |
| `rejected` | « Justificatif refusé » | Upload re-opens |
| `failed` | « Paiement par carte échoué » | Retry offered |
| `canceled` | « Paiement par carte annulé » | Retry offered |
| `expired` | « Paiement expiré » | Retry offered |

The payment state is independent of the order status: an order can be « En traitement » while its payment is awaiting a proof. Fulfilment is not blocked by payment in the baseline; staff decide when to ship.

---

## 8. Functional Data Model

### 8.1 Product
Slug (immutable once ordered), name, type (clothing / accessory), category, price, old price, description, features, stock, low-stock threshold, pre-order flag, badge, cached rating and count, optional film (link or file and poster, clothing only), **returnable flag [v2.1]**, active flag. Related: colors (name, hex), sizes (label), customisation groups with options (label, price delta, default), images, specs, related pieces, recommended accessories, reviews.

### 8.2 Cart Line Item
Product, quantity, selected color, selected size, selected options (group, option, price delta as text), and a hash of the choices that, with the cart and product, is the line's identity.

### 8.3 Favorites and Compare
One list per account or per guest session; each item is a product, unique within its list; compare is clothing only and capped at four.

### 8.4 Order
Reference (`NAY-{YYYY}-{NNNN}`), owner or guest contact, status, contact snapshot, delivery address snapshot (street, city, postal code, wilaya), delivery method, payment method and state, Chargily checkout id and URL, pricing snapshot (subtotal, discount, shipping, TVA, total), promo code, installment plan, protection tier, placed / updated / cancelled times. Each line snapshots product name, unit price, quantity and options (`color`, `size`, `options`); the product link may later disappear without harming the order.

### 8.5 Shipment Timeline
Six rows per order, one per stage, with carrier, tracking number, note, date and time, done flag and order. A stage is *reached* when ticked or dated up to now (a future date is a schedule, not an event).

### 8.6 Payment Proof
File, original filename, declared amount, transaction reference, sender note, status, review note, reviewer, review time, upload time. Kept even when rejected.

### 8.7 Store, Fitting and Alteration
Store: name, city, wilaya, address line, phone, e-mail, coordinates, hours, active. Fitting: piece, store, date, slot, contact, usual size, terms acknowledged, owner, status. Alteration: optional wardrobe entry, piece, store, tier, date, slot, owner, contact, status. Statuses: « Demandé », « Confirmé », « Terminé », « Annulé ».

### 8.8 Wardrobe Entry
Owner, product, source order line, unique piece code (17 characters, `NAY` prefix, no I, O or Q), guarantee flag, care-due date, **returned-at date [v2.1]**.

### 8.9 Delivery Geography
Wilaya (code, name, active), shipping zone (home fee, desk fee, day range, active), TVA exception rows.

### 8.10 Review
Product, author, rating 1–5, optional title and text, approved flag, verified-purchase flag, dates; one per customer per product.

### 8.11 Other Records
Promo code, installment plan, protection tier, FAQ entry, journal story, contact message, time slot, language, checkout settings, company information (identity, sales account, social links, invoice note), page-content singletons and their repeating rows, legal documents.
### 8.12 Return, Return Item, Refund Record [v2.1]
**Return request:** reference `RET-{YYYY}-{NNNN}` (sequential per year, immutable), order (kept even if the order is later archived), owner (when registered), **contact snapshot** (copied from the order, write-once), status, reason, comment, optional photo, **estimated refund** (items and shipping, frozen at request time), reviewer / decision time / decision note, receiver / reception time, refund and cancellation times, created / updated times. **Return item:** order line, quantity, snapshots of name, unit price and options, refundable amount, condition on reception, restock time. **Refund record** (one per return): amount, method (bank transfer, CCP / BaridiMob, cash at store), reference, date, recorded by. Snapshots, estimates and the refund amount are write-once. Checkout settings gain the **return window in days** (default 14).


---

## 9. Content, Informational, and Compliance Pages

### 9.1 Homepage
Hero (eyebrow, two title lines, subtitle, image, headline stats), scrolling marquee with the live store count appended, four featured pieces, category tiles (from the real categories, linking by slug), a **flagship** section (the highest-priced active clothing piece with its length, composition and other specs read from that piece), a compare teaser, a fitting call to action with the live store count, a horizontal showcase of admin panels, a « Savoir-faire » block (image), a cinematic banner (optional muted looping film, poster fallback), a carousel (admin slides, falling back to the flagship's gallery), testimonials (approved five-star reviews), and a final call to action. Copy is editable; counts and products are computed. Image slots fall back to the flagship piece's photo.

### 9.2 About (« À propos »)
Hero, mission paragraphs, « Chiffres clés » (piece count and store count are computed; two further figures are editable copy), values, timeline, leadership cards, call to action. Figures shown must be true.

### 9.3 Journal
A featured story (the newest) and a grid of the others; story pages with a plain-text body rendered with line breaks, **never as raw HTML**. No categories, authors or reading times.

### 9.4 Legal Pages
- **CGV** and **Privacy policy** are stored documents with a last-updated date and a merge syntax for the company's legal name, trade name, address and NIF / TVA number, so a change of identity never leaves a page stale.
- Department mailboxes on these pages stay as written (`legal@`, `privacy@`).
- Missing legal rows are restored by the seed commands, never by a one-time migration alone.
- **[v2.1]** The CGV carry the return policy (article 8) and the privacy policy lists return requests and refund references among the data collected. A legal row that is **still identical to an earlier seeded draft** is updated by the seed commands to the current text (and date); a row rewritten in the administration is never touched.

### 9.5 Compliance Obligations to Verify Before Launch

| Topic | Working assumption in this specification | Confirm with |
|---|---|---|
| Law 18-05 on e-commerce | Commercial-register entry; `.com.dz` hosting in Algeria | Lawyer, CNRC |
| Pre-contract and ordering steps | Offer, review step, explicit confirmation, receipt e-mail, invoice | Lawyer |
| **Tax-exclusive display with TVA added at checkout** | As the baseline does; may need to become tax-inclusive | Lawyer, accountant |
| Returns and withdrawal | **[v2.1]** A refund-only return flow exists (6.23): window, eligibility, who bears shipping and the withdrawal wording in CGV article 8 and the help-centre entries (6.23.10) are working assumptions to validate against 09-03 / 18-09; the « à faire valider » notice stays visible until then | Lawyer |
| Installment plans | Rate seeded at 0 % | Lawyer |
| Protection tiers | A merchant service, not insurance | Lawyer |
| Transaction records | Dated register retained | Accountant |
| Personal data and payment proofs | Law 18-07 as amended; ANPDP formalities; proofs reachable only by reviewers | Lawyer / ANPDP |

### 9.6 404 Page
« Cette page s'est démodée » with editable heading and body, quick links to the shop, accessories, stores and support, and a gentle entrance animation that respects reduced motion.

**[v2.1] 403 page.** Every 403 (order, return and booking pages for a stranger, unknown references included, and admin 403s) renders one fixed French page in the site layout: « Cette page ne vous est pas accessible », a primary « Retrouver ma commande » button (guest lookup by reference + purchase e-mail), and shortcuts (sign in with `next` back to the requested page, or « Mon compte » when already signed in; help filtered on returns; contact). It is the same page whether the reference exists or not, so it reveals nothing. A guest who opens a return e-mail link from another device lands here and can retrieve the order from it.

### 9.7 Editing Model
Home, About, Support and 404 copy are singletons edited in the admin, with repeating rows (stats, marquee, slides, panels, values, timeline, team) that can be added, removed and reordered without a deployment. Hardcoded in templates only: navigation, department mailboxes on legal pages, and the three-question installment FAQ.

---

## 10. Notifications, Feedback, and Micro-Interactions

### 10.1 Inline State Feedback
Running total on the Look Builder, cart totals and promo, search suggestions, FAQ search results and the installment calculator update immediately. Everything else is a normal submit.

**Rule of thumb:** AJAX exists for exactly four things — cart totals and promo, the Look Builder total, product search suggestions, FAQ search.

### 10.2 Success-State Pages
Order placement, fitting and alteration bookings each end on their own confirmation page, which prevents duplicate submission on reload.

### 10.3 Empty States
Every list defines a message and one recovery action: cart, favorites, compare, search, orders, wardrobe, stores, FAQ, booking queue.

### 10.4 Badges and Counters
Header counters for cart, favorites and compare are rendered by the server on each request and hidden at zero. Status badges use one fixed mapping per enum (see the design system).

### 10.5 Scroll-Responsive Elements
Header compression after about 60px; sticky purchase bar when the main buttons are off screen.

### 10.6 Customer Messages (all in French)

| Event | Content |
|---|---|
| Order placed | Receipt with lines, totals, tracking link; next step by payment method. Sent always |
| Transfer order | Payment instructions with the sales account and the upload link |
| Proof received | Acknowledgement to the customer |
| Proof confirmed | « Paiement confirmé » |
| Proof rejected | The reviewer's note and the re-upload link |
| Card payment confirmed / not completed | Confirmation / « Réessayer » link |
| Status changed | New status, carrier and tracking number. Registered customers may opt out |
| Tracking updated | A list of what changed. Same opt-out |
| Booking received / status changed | Date, slot, store |
| **Password reset requested / password changed [v2.1]** | Reset link (1 h, single use) / confirmation, no password inside. Never opt-out |
| **Return request received / approved / rejected / refund sent [v2.1]** | Reference, items, return instructions (the approval note), the rejection note verbatim, amount, method and reference. Sent to the contact copied on the return; never opt-out; none on reception or on the customer's own cancellation |

### 10.7 Staff Messages
New order (with admin link and customer as reply-to); proof to review (file attached); customer registered or changed (with old → new values); item added to cart (throttled to once per 15 minutes per customer and product); favorite added, removed or moved (throttled 2 minutes); rating posted, changed or removed; an order changed by a Commercial user; new booking; contact message; **new return request [v2.1]**; **a return received by a Commercial user [v2.1]** (admin inbox only). Recipients: the admin inbox, the Commercial inboxes, and members of the Commercial group with an address. All mail is best-effort, sent off the request thread and after the transaction commits.

---

## 11. Consistency, Completeness, and Practicality Review

### 11.1 Purpose of This Review
The mirrored platform exists and has been exercised; this chapter records the failures it actually hit, so the NAYRA build never repeats them, plus what remains undecided.

### 11.2 Consistency Principles
- One price implementation serves the cart, the Look Builder total, the checkout preview and the placed order.
- One enum-to-presentation mapping (badge class, icon, label) per enum, written once.
- Every number a customer reads (threshold, delivery estimate, rate) comes from the table that checkout uses.
- Company identity is read from one record everywhere.

### 11.3 Pitfalls the Build Must Prevent

| # | Pitfall (seen in the baseline) | Required safeguard | Acceptance test |
|---|---|---|---|
| P1 | Decimal stored in a JSON field breaks add-to-cart with priced options | Store deltas as text, re-cast to Decimal | Add a piece with a priced option |
| P2 | Guest cart, favorites and compare lost at login (session key rotates before the login signal) | Capture the key before login and read it in the signals | Real login view keeps all three |
| P3 | A static route shadowing a dynamic one (`running-total` caught by `<slug>`) | Literal routes first | Running total returns JSON, not 404 |
| P4 | Field-level add-to-cart errors silently ignored | Show every field error as a toast | Missing color shows a message |
| P5 | Seed or code creating tracking rows that the order signal already created | Update the signal-created rows | Seed runs twice cleanly |
| P6 | Demo users unable to log in because login used the e-mail as the username | Resolve e-mail to the real username first | Seeded user can log in |
| P7 | Booking confirmation pages readable by incrementing the id | Ownership check, 403 otherwise | Stranger gets 403 |
| P8 | Status badge classes missing for booking states | Explicit enum-to-class dict | All four booking states styled |
| P9 | Multi-line template comments printing into the page | Block comments only | No comment text in rendered HTML |
| P10 | A wrong field name in a template resolving to an empty string | Assert the value is present | Price renders in every dropdown |
| P11 | Required model field missing from an embedded form | Compare form fields to the model | Help-center form can succeed |
| P12 | Payment trusted from the browser redirect | Webhook only | Success URL leaves state pending |
| P13 | Status e-mail sent on a payment decision | Payment changes use a field-only save | One e-mail per event |
| P14 | Free-shipping threshold sized for a different catalog | Threshold is data, set for fashion | Paid tiers are reachable |
| P15 | Desk fee displayed but not charged | One fee function for display and charge | Displayed fee equals charged fee |
| P16 | Map pins framed on the wrong continent | Algeria bounding box | Algiers sits at the north centre |
| P17 | Untranslated strings | French templates, forms, errors, e-mails, admin labels | Walkthrough shows no English |

### 11.4 Completeness Check

| Customer scenario | Covered |
|---|---|
| Find a long dress under a budget | ✅ 6.1 |
| Compare two abayas | ✅ 6.6 |
| Build a look with matching accessories | ✅ 6.5 |
| Order without an account | ✅ 6.9 |
| Pay by card, transfer or on delivery | ✅ 6.9–6.10 |
| Retry a failed card payment | ✅ 6.10 |
| Retrieve a guest order later | ✅ 6.11 |
| Track a parcel | ✅ 6.11 |
| Try an item in a store | ✅ 6.12 |
| Shorten a hem | ✅ 6.13 |
| Change an order after placing it | ⚠️ Staff only |
| Cancel an order | ⚠️ Staff only |
| Return and refund | ✅ **[v2.1]** 6.23 |
| Exchange | ❌ Parked |
| Reset a forgotten password | ✅ **[v2.1]** 6.18.1 |
| Browse in Arabic | ❌ Preference stored; translations later |
| Know whether size 40 is in stock | ❌ Stock is per product |

### 11.5 Practicality Review
**Strengths:** three payment routes cover local habits, the payment lifecycle is explicit and idempotent, everything operational is editable, ownership and role scoping are enforced, and the behaviour is already verified in a running system.
**Operational realities:** per-product stock is the largest remaining gap for a fashion retailer (the return gap is closed by 6.23, refund only); manual orders depend on staff follow-up by e-mail.

### 11.6 Open Decisions

| Decision | Default used here |
|---|---|
| Final brand name, domain and availability check | « NAYRA » placeholder |
| Stock granularity | Per product (baseline); per color-size is the extension in Appendix B of the requirements |
| TVA added versus included in displayed prices | Added (baseline); legal check |
| Free-delivery threshold | 15 000 DA |
| Standard fee and express surcharge | 800 DA and 700 DA |
| Time slots | Morning and afternoon; widen in the admin if capacity is too low |
| Installment rate and terms | 0 %, three plans |
| Protection tiers wording | Merchant service |
| Interface languages | French delivered; others stored |
| Loyalty, gift packaging, confirmation calls, **exchanges [v2.1]** | Not built; see requirements Appendix B |
| **Password reset, returns and refunds [v2.1]** | Built as extensions; defaults in 6.18.1 and 6.23 (14-day window, refund only, manual refund, no « Remboursé » marker on the order payment state) |
| **Return policy wording, who bears return shipping, withdrawal rights [v2.1]** | Working assumptions; legal validation required (9.5) |

### 11.7 Recommended Phasing
1. **Foundation:** configuration tables, accounts, catalog, favorites, compare, search.
2. **Commerce:** cart, promo, four-step checkout, manual orders, tracking, invoice, guest lookup.
3. **Payments:** BaridiMob proof flow, then Chargily once the account is verified (switch on in settings).
4. **Services:** stores, fittings, alterations, staff queue, wardrobe.
5. **Content and programs:** home, about, journal, FAQ, contact, installments, protection, legal pages.
6. **Operations:** notifications, Commercial view, « Statistiques ».
7. **Extensions [v2.1]:** password reset, then returns and refunds (models, rules and e-mails, customer pages, administration, policy content).

---

## 12. Glossary of Key Terms

| Term | French UI term | Definition |
|---|---|---|
| **Accessory** | Accessoire | Scarf, bag, shoe, jewel or belt |
| **Alteration** | Retouche | Tailoring service booked at a store |
| **Availability** | Disponibilité | In stock, low stock, pre-order or sold out, derived from stock |
| **Cart Line Item** | Article du panier | A product with color, size and options, and a quantity |
| **Commercial** | Commercial | Staff group with a limited order view |
| **Compare** | Comparer | Side-by-side view of up to four clothing pieces |
| **Customisation option** | Option | A priced choice inside a group (« Avec doublure ») |
| **Favorites** | Favoris | Saved products |
| **Fitting** | Essayage | Booked try-on of a piece in a store |
| **Look Builder** | Composer ma tenue | Guided build of a piece with a live total |
| **Manual order** | Commande manuelle | Payment settled outside the site |
| **Payment Proof** | Justificatif de paiement | Uploaded receipt for a transfer |
| **Piece code** | Code pièce | Generated identifier on a wardrobe entry |
| **Refund record** | Remboursement | **[v2.1]** Manual refund of a return, with method and reference |
| **Return request** | Retour | **[v2.1]** Customer request to return pieces of a delivered order, refund only |
| **Shipping zone** | Zone de livraison | Per-wilaya fees and delay |
| **Stop desk** | Retrait en agence | Collection at the carrier's agency |
| **TVA** | TVA | Value-added tax, added at checkout |
| **Wardrobe** | Ma garde-robe | Clothing pieces the customer has bought |
| **Wilaya** | Wilaya | Algerian province; a managed list |

---

_End of Document_

---

> **Document Version:** 2.1
> **Specification Type:** Functional — Mirror Baseline plus extensions [v2.1]
> _Brand name, prices, fees and program values are illustrative. Validate Chapter 9.5 with qualified professionals and decide Chapter 11.6 before development._
