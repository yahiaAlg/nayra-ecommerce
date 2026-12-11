"""
stores.views — annuaire des magasins (spéc. 6.14).

Formulaire GET ordinaire : Entrée l'envoie, `?q=` se partage. La correspondance, la position des repères (cadre Algérie,
P16) et le lien d'itinéraire sont dans `stores.utils`. Le titre de la carte annonce le nombre TOTAL de magasins actifs,
quelle que soit la recherche ; un résultat vide propose « Voir tous les magasins ».
"""
from django.shortcuts import render

from .forms import StoreSearchForm
from .utils import get_store_directory


def store_list_view(request):
    form = StoreSearchForm(request.GET)  # toujours liée : `query()` lit les données nettoyées
    query = form.query()
    directory = get_store_directory(query)
    return render(request, "stores/store_list.html", {
        "form": form,
        "query": query,
        "stores": directory["stores"],
        "total_store_count": directory["total_store_count"],
    })
