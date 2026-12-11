"""core.http — petits outils de requête partagés par les vues (aucune règle métier)."""
from django.shortcuts import resolve_url
from django.utils.http import url_has_allowed_host_and_scheme


def is_ajax(request):
    """Le seul en-tête qui compte : celui que pose le JS du site (« en place », spéc. 5.5)."""
    return request.headers.get("x-requested-with") == "XMLHttpRequest"


def safe_next_url(request, default):
    """
    Adresse de retour `next` (POST puis GET) acceptée seulement si elle reste sur ce site ; sinon `default`
    (nom de route ou URL). Le bike redirigeait vers n'importe quelle valeur : redirection ouverte.
    """
    candidate = request.POST.get("next") or request.GET.get("next")
    if candidate and url_has_allowed_host_and_scheme(
        candidate, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return candidate
    return resolve_url(default)


def client_ip(request):
    """Adresse de l'appelant telle que Django la voit (REMOTE_ADDR). En-têtes X-Forwarded-* ignorés : falsifiables par l'appelant."""
    return request.META.get("REMOTE_ADDR", "") or "inconnue"
