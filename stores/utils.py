"""
stores.utils

Annuaire des magasins (spéc. 6.14) : recherche, position des repères sur la
carte, lien d'itinéraire.
"""

from urllib.parse import quote

from django.db.models import Q

from core.constants import wilaya_choices

from .models import Store

DIRECTIONS_URL = "https://maps.google.com/?q="


def map_pin_position(store):
    """
    Position (x %, y %) du repère sur l'image fixe de la carte. Formule
    recalée sur l'Algérie (section 17, écart n° 2) ; le bike la cadrait sur
    l'Europe. Bornée à 5–95 pour qu'un repère ne sorte jamais du cadre.
    """
    x = (float(store.longitude) + 9) / 21 * 100
    y = (38 - float(store.latitude)) / 19 * 100
    return max(5, min(95, x)), max(5, min(95, y))


def directions_url(store):
    """
    Lien « Itinéraire » construit sur la ligne d'adresse du magasin. `address`
    est déjà l'adresse complète sur une seule ligne : y ajouter ville ou wilaya
    les dupliquerait.
    """
    return DIRECTIONS_URL + quote(store.address)


def search_stores(query=""):
    """
    Magasins actifs correspondant à la recherche (nom, ville, adresse ou
    wilaya). La wilaya se tape par son nom (« Sétif ») ou par son numéro
    (« 19 ») — les Algériens désignent souvent une wilaya par son code.
    Requête vide : tous les magasins actifs.
    """
    stores = Store.objects.filter(is_active=True)
    query = (query or "").strip()
    if query:
        matching_codes = [code for code, label in wilaya_choices() if query.lower() in label.lower()]
        if query.isdigit():
            matching_codes.append(query.zfill(2))
        stores = stores.filter(
            Q(name__icontains=query) | Q(city__icontains=query)
            | Q(address__icontains=query) | Q(wilaya__in=matching_codes)
        )
    return stores


def get_store_directory(query=""):
    """
    Données de la page Magasins : le titre de la carte annonce le nombre
    **total** de magasins actifs, quelle que soit la recherche. Chaque magasin
    reçoit `map_x`, `map_y` et `maps_url` pour que le gabarit n'ait ni calcul
    ni filtre à écrire.
    """
    stores = list(search_stores(query))
    for store in stores:
        store.map_x, store.map_y = map_pin_position(store)
        store.maps_url = directions_url(store)
    return {"stores": stores, "total_store_count": Store.objects.filter(is_active=True).count()}
