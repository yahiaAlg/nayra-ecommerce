"""
core.metrics — la couche de requêtes derrière « Statistiques » (`/admin/statistiques/`, spéc. 6.22.6, 14).

Tout le filtrage passe par un seul endroit (`parse_filters` -> `filtered_orders`) : les chiffres, les graphiques, les tableaux et
l'export CSV décrivent donc EXACTEMENT les mêmes commandes.

Définitions
  * Chiffre d'affaires, commandes, panier moyen, unités : toutes les commandes de la période NON annulées. Les annulées sont
    comptées à part (nombre et taux = annulées ÷ toutes les commandes de la période).
  * « Chiffre d'affaires livré » : le sous-ensemble déjà au statut « Livrée ».
  * [v2.1] Retours : le chiffre d'affaires et le chiffre d'affaires livré sont NETS des remboursements enregistrés (RefundRecord
    d'un retour « Remboursé ») sur les commandes filtrées ; le panier moyen reste calculé sur le brut (valeur à la commande). Un
    retour appartient à la période de sa COMMANDE, pas de sa date de remboursement : les chiffres, les séries, les
    cartes « Retours » et l'export CSV lisent donc le même ensemble `filtered_orders`. Taux de retour = commandes non annulées
    ayant au moins un retour vivant ou remboursé ÷ commandes non annulées. Les tableaux produit / catégorie restent bruts.
  * Les séries dans le temps sont regroupées en Python (heure locale), pas par `TruncDay` : sur MySQL il faudrait les tables de
    fuseaux horaires, souvent absentes d'un hébergement mutualisé, et le résultat serait silencieusement vide.
  * Filtre produit / catégorie : on garde les commandes qui contiennent une ligne correspondante (leur total complet) ; les
    tableaux produit, catégorie et type ne comptent alors que les lignes correspondantes.
  * Le panneau « À traiter » ignore volontairement les filtres : c'est l'état d'aujourd'hui.

Écarts corrigés par rapport au bike : tout est en français (libellés, mois, argent « 6 900 DA ») ; le stock bas suit le seuil propre
à chaque produit ; « justificatifs à vérifier » compte les justificatifs en attente (pas les commandes) et reste réservé à
l'administrateur ; répartition par état de paiement ajoutée ; l'export CSV neutralise les formules (une cliente qui s'appelle
« =HYPERLINK(… » ne s'exécute pas dans Excel), s'ouvre dans Excel français (point-virgule, virgule décimale, BOM) et utilise les
libellés lisibles ; une wilaya désactivée garde son nom.
"""
import csv
from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db.models import Count, DecimalField, ExpressionWrapper, F, Max, Q, Sum
from django.db.models.functions import Lower
from django.utils import timezone

from catalog.models import Category, Product, ProductType
from core.constants import get_wilaya_name
from core.emails import is_commercial
from core.models import Wilaya
from core.utils import format_money
from orders.models import (
    DeliveryMethod, Order, OrderItem, OrderStatus, PaymentMethod, PaymentProof, PaymentProofStatus, PaymentState,
    RefundRecord, ReturnRequest, ReturnStatus,
)

ZERO = Decimal("0")

PRESETS = [
    ("today", "Aujourd'hui"),
    ("7d", "7 derniers jours"),
    ("30d", "30 derniers jours"),
    ("90d", "90 derniers jours"),
    ("month", "Ce mois-ci"),
    ("ytd", "Depuis le 1er janvier"),
    ("all", "Depuis toujours"),
]
GROUPS = [("auto", "Automatique"), ("day", "Jour"), ("week", "Semaine"), ("month", "Mois")]
CUSTOMER_CHOICES = [("registered", "Avec compte"), ("guest", "Invitée")]
MONTHS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]
LINE_REVENUE = ExpressionWrapper(
    F("unit_price_snapshot") * F("quantity"),
    output_field=DecimalField(max_digits=14, decimal_places=2),
)
TOP_PRODUCTS = 10
TOP_WILAYAS = 10
LOW_STOCK_SHOWN = 8


# -- Droits --------------------------------------------------------------------------------------------------------------

def can_view_statistics(user):
    """Spéc. 4.6 : l'administrateur, et le Commercial (personnel). Tout autre membre du personnel : 403."""
    return bool(user.is_active and user.is_staff and (user.is_superuser or is_commercial(user)))


def can_view_proof_queue(user):
    """Les justificatifs de paiement sont réservés à l'administrateur : le Commercial ne voit pas ce compteur."""
    return bool(user.is_active and user.is_superuser)


# -- Filtres -------------------------------------------------------------------------------------------------------------

def _parse_date(value):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def _aware(day):
    return timezone.make_aware(datetime.combine(day, time.min))


def parse_filters(params):
    """`request.GET` -> filtres nettoyés ; une valeur invalide retombe sur « pas de filtre » (jamais d'erreur)."""
    today = timezone.localdate()
    preset = params.get("preset") or "30d"
    date_from, date_to = _parse_date(params.get("date_from")), _parse_date(params.get("date_to"))

    if date_from or date_to:
        preset = "custom"
        date_to = date_to or today
        if date_from and date_from > date_to:
            date_from, date_to = date_to, date_from
    else:
        if preset not in dict(PRESETS):
            preset = "30d"
        date_to = today
        date_from = {
            "today": today,
            "7d": today - timedelta(days=6),
            "30d": today - timedelta(days=29),
            "90d": today - timedelta(days=89),
            "month": today.replace(day=1),
            "ytd": today.replace(month=1, day=1),
            "all": None,
        }[preset]

    def choice(name, valid):
        value = params.get(name, "")
        return value if value in valid else ""

    category = params.get("category", "")
    category = int(category) if category.isdigit() and Category.objects.filter(pk=category).exists() else ""
    all_wilayas = set(Wilaya.objects.values_list("code", flat=True))  # y compris les désactivées : leurs commandes existent

    return {
        "preset": preset,
        "date_from": date_from,
        "date_to": date_to,
        "group": choice("group", dict(GROUPS)) or "auto",
        "status": choice("status", OrderStatus.values),
        "payment_method": choice("payment_method", PaymentMethod.values),
        "payment_state": choice("payment_state", PaymentState.values),
        "delivery_method": choice("delivery_method", DeliveryMethod.values),
        "wilaya": choice("wilaya", all_wilayas),
        "product_type": choice("product_type", ProductType.values),
        "category": category,
        "customer": choice("customer", dict(CUSTOMER_CHOICES)),
    }


def date_bounds(filters):
    """(début, fin) aware, fin exclue ; None pour un côté ouvert."""
    start = _aware(filters["date_from"]) if filters["date_from"] else None
    end = _aware(filters["date_to"] + timedelta(days=1)) if filters["date_to"] else None
    return start, end


def _item_filter(filters):
    q = Q()
    if filters["product_type"]:
        q &= Q(product__product_type=filters["product_type"])
    if filters["category"]:
        q &= Q(product__category_id=filters["category"])
    return q


def filtered_orders(filters, start=None, end=None):
    """Les commandes qui passent tous les filtres. `start` / `end` remplacent la période (recherche de la période précédente)."""
    if start is None and end is None:
        start, end = date_bounds(filters)
    qs = Order.objects.all()
    if start:
        qs = qs.filter(placed_at__gte=start)
    if end:
        qs = qs.filter(placed_at__lt=end)
    for field in ("status", "payment_method", "payment_state", "delivery_method"):
        if filters[field]:
            qs = qs.filter(**{field: filters[field]})
    if filters["wilaya"]:
        qs = qs.filter(delivery_wilaya=filters["wilaya"])
    if filters["customer"] == "registered":
        qs = qs.filter(user__isnull=False)
    elif filters["customer"] == "guest":
        qs = qs.filter(user__isnull=True)
    item_q = _item_filter(filters)
    if item_q:
        qs = qs.filter(pk__in=OrderItem.objects.filter(item_q).values("order_id"))
    return qs


# -- Aides ---------------------------------------------------------------------------------------------------------------

def _pct(current, previous):
    if not previous:
        return None
    return float((Decimal(current) - Decimal(previous)) / Decimal(previous) * 100)


def _share(value, total):
    return float(value / total * 100) if total else 0.0


def _bucket_key(day, group):
    if group == "week":
        return day - timedelta(days=day.weekday())
    if group == "month":
        return day.replace(day=1)
    return day


def _next_bucket(day, group):
    if group == "week":
        return day + timedelta(days=7)
    if group == "month":
        return (day.replace(day=28) + timedelta(days=4)).replace(day=1)
    return day + timedelta(days=1)


def _bucket_label(day, group):
    if group == "month":
        return f"{MONTHS[day.month - 1]} {day.year}"
    return f"{day.day} {MONTHS[day.month - 1]}"


def resolve_group(filters, first_order_day=None):
    if filters["group"] != "auto":
        return filters["group"]
    start = filters["date_from"] or first_order_day
    span = ((filters["date_to"] or timezone.localdate()) - start).days + 1 if start else 1
    return "day" if span <= 31 else "week" if span <= 180 else "month"


def bar_chart(points, width=900, height=220):
    """Géométrie SVG d'un graphique en barres, calculée côté serveur : aucune bibliothèque JS, rien d'un CDN. `points` = [(étiquette, valeur, infobulle)]."""
    if not points:
        return None
    top, bottom, left = 12, 26, 4
    plot_h, plot_w = height - top - bottom, width - left - 4
    peak = max((float(v) for _, v, _ in points), default=0) or 1.0
    slot = plot_w / len(points)
    bar_w = max(min(slot * 0.72, 46), 1.5)
    every = max(1, round(len(points) / 12))
    bars = []
    for i, (label, value, tip) in enumerate(points):
        h = float(value) / peak * plot_h
        bars.append({
            "x": round(left + i * slot + (slot - bar_w) / 2, 2),
            "y": round(top + plot_h - h, 2),
            "w": round(bar_w, 2),
            "h": round(h, 2),
            "cx": round(left + i * slot + slot / 2, 2),
            "label": label if i % every == 0 else "",
            "tip": tip,
        })
    return {"width": width, "height": height, "label_y": height - 8, "base_y": top + plot_h, "bars": bars, "peak": peak}


def _hbars(rows, value_key):
    """Ajoute un `pct` de 0 à 100 (relatif au plus grand) à chaque ligne, pour les barres CSS."""
    peak = max((float(r[value_key]) for r in rows), default=0) or 1.0
    for r in rows:
        r["pct"] = round(float(r[value_key]) / peak * 100, 1)
    return rows


def _plural(n, one, many):
    return one if n in (0, 1) else many


# -- Chiffres ------------------------------------------------------------------------------------------------------------

def refunded_by_order(orders):
    """{id de commande: total remboursé} pour les retours « Remboursé » des commandes données (BR-RET-10)."""
    rows = (
        RefundRecord.objects.filter(return_request__order__in=orders, return_request__status=ReturnStatus.REFUNDED)
        .values("return_request__order_id").annotate(t=Sum("amount"))
    )
    return {r["return_request__order_id"]: r["t"] or ZERO for r in rows}


def _returns_block(orders):
    """Cartes « Retours » : lues sur les commandes filtrées, comme tout le reste."""
    valid = orders.exclude(status=OrderStatus.CANCELLED)
    returns = ReturnRequest.objects.filter(order__in=orders)
    refunded = sum(refunded_by_order(orders).values(), ZERO)
    with_return = valid.filter(returns__status__in=ReturnStatus.CONSUMING).distinct().count()
    return {
        "count": returns.count(),
        "open": returns.filter(status__in=ReturnStatus.OPEN).count(),
        "refunded_count": returns.filter(status=ReturnStatus.REFUNDED).count(),
        "refunded_total": refunded,
        "orders_with_return": with_return,
        "rate": _share(with_return, valid.count()),
    }


def _kpis(orders):
    valid = orders.exclude(status=OrderStatus.CANCELLED)
    agg = valid.aggregate(
        revenue=Sum("total"), count=Count("id"), shipping=Sum("shipping_cost"),
        discounts=Sum("discount_amount"), vat=Sum("vat_amount"),
    )
    revenue, count = agg["revenue"] or ZERO, agg["count"] or 0
    delivered = valid.filter(status=OrderStatus.DELIVERED).aggregate(r=Sum("total"))["r"] or ZERO
    units = OrderItem.objects.filter(order__in=valid).aggregate(u=Sum("quantity"))["u"] or 0
    refunds = refunded_by_order(valid)
    refunded = sum(refunds.values(), ZERO)
    refunded_delivered = sum(
        (refunds.get(pk, ZERO) for pk in valid.filter(status=OrderStatus.DELIVERED).values_list("pk", flat=True)), ZERO
    )
    return {
        "revenue": revenue - refunded, "gross_revenue": revenue, "refunded": refunded, "orders": count,
        "aov": (revenue / count).quantize(Decimal("0.01")) if count else ZERO,
        "units": units, "delivered_revenue": delivered - refunded_delivered,
        "shipping": agg["shipping"] or ZERO, "discounts": agg["discounts"] or ZERO,
        "vat": agg["vat"] or ZERO,
    }


def live_numbers(user=None):
    """À traiter MAINTENANT (ignore les filtres). Les justificatifs ne sont chiffrés que pour l'administrateur."""
    from cart.models import Cart

    carts = list(Cart.objects.filter(items__isnull=False).distinct().prefetch_related("items__product"))
    low_stock = Product.objects.filter(is_active=True, is_pre_order=False, stock_quantity__lte=F("low_stock_threshold"))
    return {
        "awaiting_fulfilment": Order.objects.filter(status=OrderStatus.PROCESSING).count(),
        "returns_to_process": ReturnRequest.objects.filter(status__in=ReturnStatus.OPEN).count(),
        "proofs_to_review": (
            PaymentProof.objects.filter(status=PaymentProofStatus.PENDING).count()
            if user is None or can_view_proof_queue(user) else None
        ),
        "open_carts": len(carts),
        "open_cart_value": sum((c.subtotal for c in carts), start=ZERO),
        "low_stock_count": low_stock.count(),
        "low_stock": list(low_stock.order_by("stock_quantity", "name")[:LOW_STOCK_SHOWN]),
    }


def build_metrics(filters, user=None):
    start, end = date_bounds(filters)
    orders = filtered_orders(filters)
    valid = orders.exclude(status=OrderStatus.CANCELLED)
    item_q = _item_filter(filters)

    kpi = _kpis(orders)
    total_orders = orders.count()
    cancelled = orders.filter(status=OrderStatus.CANCELLED).count()

    # Période précédente de même durée, seulement si les deux bornes sont connues.
    previous = None
    if start and end:
        span = end - start
        prev = _kpis(filtered_orders(filters, start - span, start))
        previous = {
            "revenue": _pct(kpi["revenue"], prev["revenue"]),
            "orders": _pct(kpi["orders"], prev["orders"]),
            "aov": _pct(kpi["aov"], prev["aov"]),
            "units": _pct(kpi["units"], prev["units"]),
        }

    # -- séries dans le temps (regroupement en Python, heure locale) --
    refunds = refunded_by_order(orders)
    rows = list(orders.values_list("placed_at", "total", "status", "pk"))
    first_day = timezone.localtime(min(r[0] for r in rows)).date() if rows else None
    group = resolve_group(filters, first_day)
    revenue_by, count_by = defaultdict(Decimal), defaultdict(int)
    for placed_at, total, status, pk in rows:
        if status == OrderStatus.CANCELLED:
            continue
        key = _bucket_key(timezone.localtime(placed_at).date(), group)
        revenue_by[key] += total - refunds.get(pk, ZERO)  # net des remboursements, rattaché à la date de la commande
        count_by[key] += 1
    series_start = filters["date_from"] or first_day
    series_end = filters["date_to"] or timezone.localdate()
    series, revenue_pts, order_pts = [], [], []
    if series_start:
        cursor = _bucket_key(series_start, group)
        guard = 0
        while cursor <= series_end and guard < 800:
            label = _bucket_label(cursor, group)
            rev, cnt = revenue_by.get(cursor, ZERO), count_by.get(cursor, 0)
            series.append({"label": label, "revenue": rev, "orders": cnt})
            revenue_pts.append((label, rev, f"{label} : {format_money(rev)} ({cnt} {_plural(cnt, 'commande', 'commandes')})"))
            order_pts.append((label, cnt, f"{label} : {cnt} {_plural(cnt, 'commande', 'commandes')}"))
            cursor, guard = _next_bucket(cursor, group), guard + 1

    # -- répartitions --
    status_labels = dict(OrderStatus.choices)
    by_status = _hbars([
        {"label": status_labels.get(r["status"], r["status"]), "count": r["n"], "value": r["t"] or ZERO}
        for r in orders.values("status").annotate(n=Count("id"), t=Sum("total")).order_by("-n")
    ], "count")

    def breakdown(field, labels):
        return _hbars([
            {"label": labels.get(r[field], r[field] or "—"), "count": r["n"], "value": r["t"] or ZERO}
            for r in valid.values(field).annotate(n=Count("id"), t=Sum("total")).order_by("-t")
        ], "value")

    by_payment = breakdown("payment_method", dict(PaymentMethod.choices))
    by_payment_state = breakdown("payment_state", dict(PaymentState.choices))
    by_delivery = breakdown("delivery_method", dict(DeliveryMethod.choices))
    by_wilaya = _hbars([
        {"label": get_wilaya_name(r["delivery_wilaya"]), "count": r["n"], "value": r["t"] or ZERO}
        for r in valid.values("delivery_wilaya").annotate(n=Count("id"), t=Sum("total")).order_by("-t")[:TOP_WILAYAS]
    ], "value")

    # -- côté produit --
    lines = OrderItem.objects.filter(order__in=valid)
    if item_q:
        lines = lines.filter(item_q)
    line_total = lines.aggregate(t=Sum(LINE_REVENUE))["t"] or ZERO
    top_products = [
        {"name": r["name"], "units": r["units"], "revenue": r["revenue"] or ZERO, "share": _share(r["revenue"] or ZERO, line_total)}
        for r in lines.values("product_id").annotate(
            name=Max("product_name_snapshot"), units=Sum("quantity"), revenue=Sum(LINE_REVENUE),
        ).order_by("-revenue")[:TOP_PRODUCTS]
    ]
    by_category = _hbars([
        {"label": r["product__category__name"] or "(produit supprimé)", "count": r["units"], "value": r["revenue"] or ZERO}
        for r in lines.values("product__category__name").annotate(units=Sum("quantity"), revenue=Sum(LINE_REVENUE)).order_by("-revenue")
    ], "value")
    type_labels = dict(ProductType.choices)
    by_type = _hbars([
        {"label": type_labels.get(r["product__product_type"], "(produit supprimé)"), "count": r["units"], "value": r["revenue"] or ZERO}
        for r in lines.values("product__product_type").annotate(units=Sum("quantity"), revenue=Sum(LINE_REVENUE)).order_by("-revenue")
    ], "value")

    # -- clientes --
    User = get_user_model()
    new_users = User.objects.filter(is_staff=False)
    if start:
        new_users = new_users.filter(date_joined__gte=start)
    if end:
        new_users = new_users.filter(date_joined__lt=end)
    buyers = set(valid.annotate(e=Lower("contact_email")).values_list("e", flat=True))
    returning = set()
    if start and buyers:
        buyer_list = list(buyers)
        for i in range(0, len(buyer_list), 500):
            returning |= set(
                Order.objects.filter(placed_at__lt=start).exclude(status=OrderStatus.CANCELLED)
                .annotate(e=Lower("contact_email")).filter(e__in=buyer_list[i:i + 500]).values_list("e", flat=True)
            )
    registered_orders = valid.filter(user__isnull=False).count()

    return {
        "kpi": kpi, "previous": previous, "total_orders": total_orders,
        "cancelled": cancelled, "cancel_rate": _share(cancelled, total_orders),
        "group": group, "group_label": dict(GROUPS)[group].lower(), "series": series,
        "revenue_chart": bar_chart(revenue_pts), "orders_chart": bar_chart(order_pts),
        "by_status": by_status, "by_payment": by_payment, "by_payment_state": by_payment_state, "by_delivery": by_delivery,
        "by_wilaya": by_wilaya, "by_category": by_category, "by_type": by_type,
        "top_products": top_products, "lines_total": line_total,
        "customers": {
            "new": new_users.count(), "buyers": len(buyers),
            "returning": len(buyers & returning), "new_buyers": len(buyers - returning),
            "registered_share": _share(registered_orders, kpi["orders"]),
        },
        "returns": _returns_block(orders),
        "live": live_numbers(user),
        "recent_orders": list(orders.select_related("user")[:10]),
    }


# -- Export CSV ----------------------------------------------------------------------------------------------------------
CSV_HEADER = [
    "Référence", "Date", "Statut", "Mode de paiement", "État du paiement", "Livraison", "Wilaya",
    "Cliente", "E-mail", "Téléphone", "Sous-total", "Remise", "Livraison (DA)", "TVA", "Total",
    "Retours", "Remboursé (DA)",
]
_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")


def _safe_cell(value):
    """Un champ saisi par une cliente ne doit jamais s'exécuter comme une formule dans Excel : on le préfixe d'une apostrophe."""
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(_FORMULA_STARTS) else text


def _amount(value):
    return str(value).replace(".", ",")  # Excel en français lit « 1000,00 » comme un nombre, pas « 1000.00 »


def export_csv(filters, response):
    """Écrit EXACTEMENT les commandes filtrées. Point-virgule + virgule décimale : s'ouvre directement dans Excel en français."""
    writer = csv.writer(response, delimiter=";")
    writer.writerow(CSV_HEADER)
    orders = filtered_orders(filters)
    refunds = refunded_by_order(orders)  # même ensemble filtré que la page
    return_counts = dict(
        ReturnRequest.objects.filter(order__in=orders).values_list("order_id").annotate(n=Count("id"))
    )
    for o in orders.order_by("placed_at").iterator():
        writer.writerow([
            o.reference, timezone.localtime(o.placed_at).strftime("%d/%m/%Y %H:%M"), o.get_status_display(),
            o.get_payment_method_display(), o.get_payment_state_display(), o.get_delivery_method_display(),
            get_wilaya_name(o.delivery_wilaya),
            _safe_cell(f"{o.contact_first_name} {o.contact_last_name}"), _safe_cell(o.contact_email), _safe_cell(o.contact_phone),
            _amount(o.subtotal), _amount(o.discount_amount), _amount(o.shipping_cost), _amount(o.vat_amount), _amount(o.total),
            return_counts.get(o.pk, 0), _amount(refunds.get(o.pk, ZERO).quantize(Decimal("0.01"))),
        ])
    return response
