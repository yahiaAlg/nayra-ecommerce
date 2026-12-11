"""
orders.views — commande en quatre étapes (spéc. 6.9), confirmation et paiement (6.10), suivi, facture et
« Retrouver ma commande » (6.11).

L'avancement du tunnel vit dans la session (`request.session["checkout"]`, JSON : identifiants et chaînes, jamais
d'objets ni de Decimal). Rien n'est écrit en base avant « Valider la commande » : une commande n'existe que complète
(BR-ORD-01/02). Aucune règle métier ici : les prix, les frais, la revalidation et la création sont dans
`orders.utils` / `core.utils`, la validation dans `orders.forms`.

Écarts corrigés par rapport au bike :
  * la table des prix attendus est figée à l'affichage de « Vérification » (le bike la recalculait au moment du POST,
    donc ne détectait jamais rien) ;
  * les étapes mémorisées sont revalidées avant la commande (wilaya retirée, carte coupée entre-temps) ;
  * une commande qui n'est pas à la visiteuse renvoie vers « Retrouver ma commande » même si la référence n'existe
    pas : on ne révèle pas quelles références existent ;
  * le paiement par carte passe par une seule fonction (`orders.payments.start_card_payment`) ;
  * la confirmation et le webhook ne décident jamais du paiement depuis la redirection du navigateur (P12).
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_POST

from cart.utils import clear_promo_from_session, get_applied_promo_code, get_cart
from core.constants import get_wilaya_name
from core.forms import flatten_errors, user_contact_initial
from core.models import CheckoutSettings
from core.utils import get_delivery_options, get_delivery_options_by_wilaya

from .chargily import MalformedWebhook, parse_webhook_body, process_webhook_event, verify_webhook_signature
from .forms import (
    CheckoutDeliveryForm,
    CheckoutInformationForm,
    CheckoutPaymentForm,
    GuestOrderLookupForm,
    OrderStatusFilterForm,
    PaymentProofForm,
    ReturnRequestForm,
    ReturnStatusFilterForm,
)
from .models import DeliveryMethod, Order, OrderStatus, PaymentMethod, PaymentState, ReturnRequest, ReturnStatus
from .payments import CardPaymentError, start_card_payment
from .returns import cancel_by_customer, create_return_request, return_ineligibility, return_timeline, returnable_lines
from .utils import (
    CheckoutValidationError,
    can_access_order,
    create_order_from_cart,
    get_cart_summary,
    grant_guest_order_access,
)

CHECKOUT_SESSION_KEY = "checkout"
STEP_ROUTES = {
    "information": "orders:checkout_information",
    "delivery": "orders:checkout_delivery",
    "payment": "orders:checkout_payment",
}
EMPTY_CART_MESSAGE = "Votre panier est vide."
CARD_RETRY_ERROR = "Nous n'avons pas pu joindre le service de paiement. Réessayez dans un instant."

RETURN_STATUS_FILTERS = [("all", "Tous")] + [(value, label) for value, label in ReturnStatus.choices]
STATUS_FILTERS = [("all", "Toutes")] + [
    (OrderStatus.PROCESSING, "En traitement"),
    (OrderStatus.SHIPPED, "Expédiées"),
    (OrderStatus.DELIVERED, "Livrées"),
    (OrderStatus.CANCELLED, "Annulées"),
]


# -- Session du tunnel --------------------------------------------------------

def _checkout(request):
    return request.session.get(CHECKOUT_SESSION_KEY, {})


def _save_step(request, step, data):
    checkout = dict(_checkout(request))
    checkout[step] = data
    checkout.pop("review_snapshot", None)  # toute modification invalide ce qui avait été montré à « Vérification »
    request.session[CHECKOUT_SESSION_KEY] = checkout


def _drop_snapshot(request):
    checkout = dict(_checkout(request))
    if checkout.pop("review_snapshot", None) is not None:
        request.session[CHECKOUT_SESSION_KEY] = checkout


def _reset_checkout(request):
    request.session.pop(CHECKOUT_SESSION_KEY, None)


def _empty_cart_redirect(request, cart):
    if cart.item_count == 0:
        messages.info(request, EMPTY_CART_MESSAGE)
        return redirect("cart:cart_detail")
    return None


def _locked(request, required_step):
    """Une étape ne s'ouvre qu'une fois la précédente complète : renvoie vers la première étape manquante."""
    checkout = _checkout(request)
    order = ["information", "delivery", "payment"]
    for step in order[: order.index(required_step) + 1] if required_step in order else order:
        if step != required_step and step not in checkout:
            return redirect(STEP_ROUTES[step])
    return None


def _summary(request, cart):
    """Récapitulatif persistant : livraison inconnue (« Calculée une fois l'adresse et le mode choisis ») jusqu'à l'étape 2."""
    delivery = _checkout(request).get("delivery")
    return get_cart_summary(
        cart,
        promo_code=get_applied_promo_code(request),
        wilaya_code=delivery["wilaya"] if delivery else None,
        delivery_method=delivery["delivery_method"] if delivery else DeliveryMethod.STANDARD,
    )


def _base_context(request, cart, step):
    return {"cart": cart, "step": step, "summary": _summary(request, cart),
            "promo_code": get_applied_promo_code(request), "delivery_done": "delivery" in _checkout(request)}


# -- Étape 1 : coordonnées ----------------------------------------------------

@require_http_methods(["GET", "POST"])
def checkout_information_view(request):
    cart = get_cart(request)
    if (bounce := _empty_cart_redirect(request, cart)):
        return bounce

    if request.method == "POST":
        form = CheckoutInformationForm(request.POST)
        if form.is_valid():
            _save_step(request, "information", form.cleaned_data)
            return redirect("orders:checkout_delivery")
    else:
        form = CheckoutInformationForm(initial=_checkout(request).get("information") or user_contact_initial(request.user))
    return render(request, "orders/checkout_information.html", {"form": form, **_base_context(request, cart, 1)})


# -- Étape 2 : livraison ------------------------------------------------------

def _default_address_initial(user):
    if not user.is_authenticated:
        return {}
    address = user.addresses.filter(is_default=True).first() or user.addresses.first()
    if address is None:
        return {}
    return {"street": address.street, "city": address.city, "postal_code": address.postal_code, "wilaya": address.wilaya}


@require_http_methods(["GET", "POST"])
def checkout_delivery_view(request):
    cart = get_cart(request)
    if (bounce := _empty_cart_redirect(request, cart)) or (bounce := _locked(request, "delivery")):
        return bounce

    saved = _checkout(request).get("delivery") or {}
    if request.method == "POST":
        form = CheckoutDeliveryForm(request.POST)
        if form.is_valid():
            _save_step(request, "delivery", form.cleaned_data)
            return redirect("orders:checkout_payment")
        selected_wilaya = request.POST.get("wilaya", "")
    else:
        initial = saved or _default_address_initial(request.user)
        form = CheckoutDeliveryForm(initial=initial)
        selected_wilaya = initial.get("wilaya", "")

    subtotal = cart.subtotal
    return render(request, "orders/checkout_delivery.html", {
        "form": form, **_base_context(request, cart, 2),
        # Tarif affiché = tarif facturé (P15) : mêmes fonctions que la commande, pour la wilaya choisie…
        "delivery_options": get_delivery_options(subtotal=subtotal, wilaya_code=selected_wilaya) if selected_wilaya else None,
        # …et pour toutes les wilayas, afin que le tarif suive le menu sans aller-retour serveur.
        "delivery_options_by_wilaya": get_delivery_options_by_wilaya(subtotal=subtotal),
        "checkout_settings": CheckoutSettings.get_safe(),
    })


# -- Étape 3 : paiement -------------------------------------------------------

def _payment_session_data(cleaned):
    return {
        "payment_method": cleaned["payment_method"],
        "save_payment_method": bool(cleaned["save_payment_method"]),
        "installment_plan": cleaned["installment_plan"].pk if cleaned.get("installment_plan") else "",
        "protection_tier": cleaned["protection_tier"].pk if cleaned.get("protection_tier") else "",
    }


@require_http_methods(["GET", "POST"])
def checkout_payment_view(request):
    cart = get_cart(request)
    if (bounce := _empty_cart_redirect(request, cart)) or (bounce := _locked(request, "payment")):
        return bounce

    if request.method == "POST":
        form = CheckoutPaymentForm(request.POST)
        if form.is_valid():
            _save_step(request, "payment", _payment_session_data(form.cleaned_data))
            return redirect("orders:checkout_review")
    else:
        saved = _checkout(request).get("payment") or {}
        form = CheckoutPaymentForm(initial={
            "payment_method": saved.get("payment_method") or PaymentMethod.MANUAL,  # « Commande manuelle » par défaut
            "save_payment_method": saved.get("save_payment_method", True),
            "installment_plan": saved.get("installment_plan") or None,
            "protection_tier": saved.get("protection_tier") or None,
        })
    return render(request, "orders/checkout_payment.html", {
        "form": form, **_base_context(request, cart, 3), "checkout_settings": CheckoutSettings.get_safe(),
    })


# -- Étape 4 : vérification et validation -------------------------------------

def _revalidated_steps(request, checkout):
    """
    Rejoue les trois formulaires sur ce que la session a mémorisé : une wilaya retirée ou la carte coupée depuis
    l'ouverture du tunnel ne doivent pas passer. Retourne (formulaires, None) ou (None, redirection).
    """
    forms = {
        "information": CheckoutInformationForm(checkout["information"]),
        "delivery": CheckoutDeliveryForm(checkout["delivery"]),
        "payment": CheckoutPaymentForm(checkout["payment"]),
    }
    for step, form in forms.items():
        if not form.is_valid():
            for message in flatten_errors(form):
                messages.error(request, message)
            return None, redirect(STEP_ROUTES[step])
    return forms, None


def _review_snapshot(cart):
    """Ce que « Vérification » montre : prix unitaire et quantité de chaque ligne (JSON : clés et valeurs en chaînes)."""
    items = list(cart.items.all())
    return {
        "prices": {str(i.pk): str(i.unit_price) for i in items},
        "quantities": {str(i.pk): i.quantity for i in items},
    }


@require_http_methods(["GET", "POST"])
def checkout_review_view(request):
    cart = get_cart(request)
    if (bounce := _empty_cart_redirect(request, cart)) or (bounce := _locked(request, "review")):
        return bounce
    checkout = _checkout(request)

    forms, bounce = _revalidated_steps(request, checkout)
    if bounce:
        return bounce
    delivery, payment = forms["delivery"].cleaned_data, forms["payment"].cleaned_data

    if request.method == "POST":
        return _place_order(request, cart, checkout, forms)

    session_checkout = dict(checkout)
    session_checkout["review_snapshot"] = _review_snapshot(cart)
    request.session[CHECKOUT_SESSION_KEY] = session_checkout

    return render(request, "orders/checkout_review.html", {
        **_base_context(request, cart, 4),
        "information": forms["information"].cleaned_data,
        "delivery": delivery,
        "payment": payment,
        "installment_plan": payment.get("installment_plan"),
        "protection_tier": payment.get("protection_tier"),
        "delivery_wilaya_display": get_wilaya_name(delivery["wilaya"]),
        "delivery_method_display": DeliveryMethod(delivery["delivery_method"]).label,
        "payment_method_display": PaymentMethod(payment["payment_method"]).label,
    })


def _place_order(request, cart, checkout, forms):
    snapshot = checkout.get("review_snapshot")
    current = _review_snapshot(cart)
    if not snapshot or snapshot["quantities"] != current["quantities"]:
        # Rien n'a été montré, ou le panier a bougé depuis : on remontre « Vérification » avant de créer quoi que ce soit.
        messages.warning(request, "Votre panier a changé. Vérifiez votre commande avant de la valider.")
        return redirect("orders:checkout_review")

    info, delivery, payment = (forms[k].cleaned_data for k in ("information", "delivery", "payment"))
    is_guest = not request.user.is_authenticated
    try:
        order = create_order_from_cart(
            cart,
            user=None if is_guest else request.user,
            guest_email=info["email"] if is_guest else "",
            guest_name=f'{info["first_name"]} {info["last_name"]}' if is_guest else "",
            guest_phone=info["phone"] if is_guest else "",
            contact_first_name=info["first_name"], contact_last_name=info["last_name"],
            contact_email=info["email"], contact_phone=info["phone"],
            delivery_street=delivery["street"], delivery_city=delivery["city"],
            delivery_postal_code=delivery["postal_code"], delivery_wilaya=delivery["wilaya"],
            delivery_method=delivery["delivery_method"],
            payment_method=payment["payment_method"], save_payment_method=payment["save_payment_method"],
            promo_code=get_applied_promo_code(request),
            installment_plan=payment.get("installment_plan"), protection_tier=payment.get("protection_tier"),
            expected_prices={int(pk): price for pk, price in snapshot["prices"].items()},
        )
    except CheckoutValidationError as exc:
        # Rien n'a été créé : chaque ligne en cause est expliquée, la cliente corrige son panier.
        for issue in exc.issues:
            messages.error(request, issue.message)
        _drop_snapshot(request)  # le cliché est périmé ; les étapes saisies restent
        return redirect("cart:cart_detail")

    _reset_checkout(request)
    clear_promo_from_session(request)
    request.session["last_order_reference"] = order.reference
    grant_guest_order_access(request, order)
    messages.success(request, f"Commande {order.reference} enregistrée.")

    if order.uses_card_gateway:
        try:
            return redirect(start_card_payment(order))
        except CardPaymentError:
            # La commande existe : on ne la perd pas. La page de paiement propose « Réessayer ».
            messages.warning(
                request,
                "Votre commande est enregistrée, mais le service de paiement est injoignable pour le moment. "
                "Vous pouvez régler par carte depuis la page de paiement.",
            )
            return redirect("orders:order_payment", reference=order.reference)
    return redirect("orders:order_success", reference=order.reference)  # Post-Redirect-Get


# -- Accès aux pages d'une commande ------------------------------------------

def _owned_order(request, reference, queryset=None):
    """
    (commande, None) si la visiteuse y a accès, sinon (None, redirection vers « Retrouver ma commande »).
    Une référence inconnue donne la même redirection : on ne révèle pas quelles références existent.
    """
    queryset = queryset if queryset is not None else Order.objects.all()
    order = queryset.filter(reference=reference).first()
    if order is None or not can_access_order(request, order):
        return None, redirect("orders:guest_order_lookup")
    return order, None


def order_success_view(request, reference):
    order, bounce = _owned_order(request, reference, Order.objects.prefetch_related("items__product__images", "shipment_events"))
    return bounce or render(request, "orders/order_success.html", {"order": order})


@login_required
def order_list_view(request):
    form = OrderStatusFilterForm(request.GET)
    status = form.selected_status()
    all_orders = Order.objects.filter(user=request.user).prefetch_related("items")
    return render(request, "orders/order_list.html", {
        "orders": all_orders.filter(status=status) if status else all_orders,
        "form": form,
        "selected_status": status or "all",
        "status_filters": STATUS_FILTERS,
        "orders_count": all_orders.count(),
    })


def order_detail_view(request, reference):
    order, bounce = _owned_order(request, reference, Order.objects.prefetch_related("items__product__images", "shipment_events", "payment_proofs"))
    if bounce:
        return bounce
    returns = list(order.returns.all())  # plus récent d'abord (ordre du modèle)
    # Le bloc « Retour » n'apparaît que pour une commande livrée (demande possible ou phrase d'explication) ou qui en a déjà.
    show_returns = order.status == OrderStatus.DELIVERED or bool(returns)
    return render(request, "orders/order_detail.html", {
        "order": order, "PaymentState": PaymentState, "returns": returns, "show_returns": show_returns,
        "return_problem": return_ineligibility(order) if show_returns else None,
    })


def order_track_view(request, reference):
    """Toujours les six étapes : faite = cochée ou datée jusqu'à maintenant ; la première non faite est « en cours »."""
    order, bounce = _owned_order(request, reference, Order.objects.prefetch_related("shipment_events", "items__product__images"))
    if bounce:
        return bounce
    events = list(order.shipment_events.all())
    current_marked = False
    for event in events:
        event.is_done = event.is_reached
        event.is_current = not event.is_done and not current_marked
        current_marked = current_marked or event.is_current
    carrier_event = next((e for e in events if e.carrier or e.tracking_number), None)
    return render(request, "orders/order_track.html", {"order": order, "events": events, "carrier_event": carrier_event})


def order_invoice_view(request, reference):
    order, bounce = _owned_order(request, reference, Order.objects.prefetch_related("items__product__images"))
    return bounce or render(request, "orders/order_invoice.html", {"order": order})


@require_http_methods(["GET", "POST"])
def guest_order_lookup_view(request):
    """« Retrouver ma commande » : référence + e-mail d'achat ; un seul message d'échec (BR-ORD-04)."""
    if request.method == "POST":
        form = GuestOrderLookupForm(request.POST)
        if form.is_valid():
            order = form.get_order()
            grant_guest_order_access(request, order)
            return redirect("orders:order_detail", reference=order.reference)
    else:
        form = GuestOrderLookupForm()
    return render(request, "orders/guest_order_lookup.html", {"form": form})


# -- Retours (extension, tranche 23 / 2c) ------------------------------------------------------------------------
#
# Mêmes règles d'accès que les réservations (P7) : la propriétaire connectée ou la session qui a passé / retrouvé la
# commande (can_access_order) ; toute autre personne reçoit 403, y compris pour une référence inconnue (rien n'est
# révélé). Aucune règle de montant ici : returns.build_return_pricing est appelée par le formulaire et par la création.

def _order_or_403(request, reference):
    order = Order.objects.filter(reference=reference).first()
    if order is None or not can_access_order(request, order):
        raise PermissionDenied
    return order


def _return_or_403(request, reference):
    return_request = ReturnRequest.objects.select_related("order").prefetch_related("items").filter(reference=reference).first()
    if return_request is None or not can_access_order(request, return_request.order):
        raise PermissionDenied
    return return_request


@require_http_methods(["GET", "POST"])
def return_request_view(request, reference):
    """
    Formulaire de demande : lignes et quantités, motif, commentaire, photo (défaut). « Calculer le remboursement »
    réaffiche la page avec l'estimation serveur (aucun AJAX) ; « Envoyer la demande » crée le retour puis redirige
    (Post-Redirect-Get) vers la confirmation. Une commande qui n'accepte pas de retour renvoie vers son détail,
    avec la raison en une phrase.
    """
    order = _order_or_403(request, reference)
    problem = return_ineligibility(order)
    if problem:
        messages.info(request, problem)
        return redirect("orders:order_detail", reference=order.reference)

    lines = returnable_lines(order)
    pricing, photo_dropped = None, False
    if request.method == "POST":
        form = ReturnRequestForm(request.POST, request.FILES, order=order, lines=lines)
        if form.is_valid():
            if "preview" in request.POST:
                pricing = form.pricing()
                photo_dropped = bool(form.cleaned_data.get("photo"))  # un champ fichier ne se réaffiche pas rempli
            else:
                try:
                    return_request = create_return_request(
                        order, form.chosen_quantities(), reason=form.cleaned_data["reason"],
                        comment=form.cleaned_data["comment"], photo=form.cleaned_data.get("photo"),
                    )
                except ValidationError as exc:  # la commande a changé entre l'affichage et l'envoi : rien n'est créé
                    for message in exc.messages:
                        form.add_error(None, message)
                else:
                    messages.success(request, f"Demande de retour {return_request.reference} enregistrée.")
                    return redirect("orders:return_confirmation", reference=return_request.reference)
        for message in flatten_errors(form):
            messages.error(request, message)
    else:
        form = ReturnRequestForm(order=order, lines=lines)
    return render(request, "orders/return_request.html", {
        "order": order, "form": form, "pricing": pricing, "photo_dropped": photo_dropped,
    })


def return_confirmation_view(request, reference):
    return render(request, "orders/return_confirmation.html", {"return_request": _return_or_403(request, reference)})


@login_required
def return_list_view(request):
    form = ReturnStatusFilterForm(request.GET)
    status = form.selected_status()
    all_returns = ReturnRequest.objects.filter(user=request.user).select_related("order").prefetch_related("items")
    return render(request, "orders/return_list.html", {
        "returns": all_returns.filter(status=status) if status else all_returns,
        "selected_status": status or "all",
        "status_filters": RETURN_STATUS_FILTERS,
        "returns_count": all_returns.count(),
    })


def return_detail_view(request, reference):
    return_request = _return_or_403(request, reference)
    return render(request, "orders/return_detail.html", {
        "return_request": return_request,
        "order": return_request.order,
        "timeline": return_timeline(return_request),
        "refund": getattr(return_request, "refund", None),
    })


@require_POST
def return_cancel_view(request, reference):
    """Annulation par la cliente (demandé ou approuvé) ; un double clic ou un onglet périmé donne le message de returns._locked."""
    return_request = _return_or_403(request, reference)
    try:
        cancel_by_customer(return_request)
    except ValidationError as exc:
        for message in exc.messages:
            messages.error(request, message)
    else:
        messages.success(request, f"Votre demande de retour {return_request.reference} est annulée.")
    return redirect("orders:return_detail", reference=return_request.reference)


# -- Page de paiement ---------------------------------------------------------

@require_http_methods(["GET", "POST"])
def order_payment_view(request, reference):
    """
    Une seule page pour les deux modes en ligne :
      * carte : « Payer maintenant » / « Réessayer ». Un paiement vivant est repris, pas recréé (c'est le travail de
        `start_card_payment`). `?retour=succes|echec` n'affiche qu'une bannière : seul le webhook signé confirme (P12) ;
      * virement : compte de vente + téléversement du justificatif.
    Toute autre commande est renvoyée vers son détail.
    """
    order, bounce = _owned_order(request, reference, Order.objects.prefetch_related("payment_proofs"))
    if bounce:
        return bounce

    if order.uses_card_gateway:
        if request.method == "POST":
            if order.can_retry_card_payment or order.can_resume_card_checkout:
                try:
                    return redirect(start_card_payment(order))
                except CardPaymentError:
                    messages.error(request, CARD_RETRY_ERROR)
            return redirect("orders:order_payment", reference=order.reference)
        return render(request, "orders/order_payment.html", {
            "order": order, "PaymentState": PaymentState, "card_return": request.GET.get("retour", ""),
        })

    if not order.requires_payment_proof:
        return redirect("orders:order_detail", reference=order.reference)

    form = None
    if request.method == "POST":
        if not order.can_upload_payment_proof:
            messages.error(request, "Cette commande n'attend pas de justificatif pour le moment.")
            return redirect("orders:order_payment", reference=order.reference)
        form = PaymentProofForm(request.POST, request.FILES, order=order)
        if form.is_valid():
            proof = form.save(commit=False)
            proof.order = order
            proof.save()  # le signal passe la commande en vérification et envoie les deux e-mails
            messages.success(request, "Justificatif reçu. Nous le vérifions et vous écrivons dès que c'est fait.")
            return redirect("orders:order_payment", reference=order.reference)
    elif order.can_upload_payment_proof:
        form = PaymentProofForm(order=order)

    return render(request, "orders/order_payment.html", {
        "order": order, "form": form, "PaymentState": PaymentState,
        "latest_proof": order.latest_payment_proof, "proofs": order.payment_proofs.all(),
    })


# -- Webhook Chargily ---------------------------------------------------------------------------------------------

@csrf_exempt
@require_POST
def chargily_webhook_view(request):
    """
    Avis de serveur à serveur : le SEUL signal qui règle un paiement par carte (BR-PAY-04, P12).

    `csrf_exempt` : l'appelant est Chargily, sans session ni jeton ; l'authenticité vient de la signature HMAC du corps
    brut (en-tête `signature`), lue AVANT tout parsing. Signature absente ou fausse : 403, rien n'est lu. Corps signé
    mais illisible : 400. Ensuite toujours 200 — commande inconnue, événement non géré, rejeu, paiement déjà confirmé,
    ancien paiement : Chargily relance sur tout code non 2xx, et relancer ce que nous avons compris sans agir ne sert à rien.
    """
    payload = request.body
    if not verify_webhook_signature(payload, request.headers.get("signature", "")):
        return HttpResponse(status=403)
    try:
        event_type, data = parse_webhook_body(payload)
    except MalformedWebhook:
        return HttpResponse(status=400)
    process_webhook_event(event_type, data)
    return JsonResponse({})
