"""
core.admin_views — la page « Statistiques » (`/admin/statistiques/`, spéc. 6.22.6).

Accès : l'administrateur et le Commercial (spéc. 4.6) ; un autre membre du personnel reçoit 403, une visiteuse ou une cliente est
renvoyée vers la connexion de l'administration (`admin.site.admin_view`). Le compteur « justificatifs à vérifier » est réservé à
l'administrateur : les justificatifs sont des données financières que le Commercial ne voit nulle part.
"""
from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone

from catalog.models import Category, ProductType
from core import metrics
from core.constants import wilaya_choices
from orders.models import DeliveryMethod, OrderStatus, PaymentMethod, PaymentState


def statistics_view(request):
    if not metrics.can_view_statistics(request.user):
        raise PermissionDenied

    filters = metrics.parse_filters(request.GET)

    if request.GET.get("export") == "csv":
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="nayra-commandes-{timezone.localdate():%Y%m%d}.csv"'
        response.write("\ufeff")  # BOM : Excel lit correctement les accents
        return metrics.export_csv(filters, response)

    query = request.GET.copy()
    query.pop("export", None)
    return render(request, "admin/core/statistiques.html", {
        **admin.site.each_context(request),
        "title": "Statistiques",
        "filters": filters,
        "m": metrics.build_metrics(filters, request.user),
        "presets": metrics.PRESETS,
        "groups": metrics.GROUPS,
        "customer_choices": metrics.CUSTOMER_CHOICES,
        "status_choices": OrderStatus.choices,
        "payment_method_choices": PaymentMethod.choices,
        "payment_state_choices": PaymentState.choices,
        "delivery_choices": DeliveryMethod.choices,
        "product_type_choices": ProductType.choices,
        "wilaya_choices": wilaya_choices(),
        "categories": Category.objects.order_by("product_type", "name"),
        "querystring": query.urlencode(),
        "can_see_proofs": metrics.can_view_proof_queue(request.user),
    })
