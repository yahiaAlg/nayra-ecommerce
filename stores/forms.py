"""
stores.forms

Spec 6.14 : la recherche de magasins (nom, ville, adresse ou wilaya, par nom
ou par numéro) est un formulaire GET ordinaire ; Entrée l'envoie. La
correspondance est dans stores.utils.search_stores.
"""

from django import forms

from core.forms import StyledFormMixin


class StoreSearchForm(StyledFormMixin, forms.Form):
    q = forms.CharField(required=False, max_length=100, label="Rechercher un magasin")

    def query(self):
        """Le texte cherché, nettoyé ; chaîne vide quand le champ est vide ou invalide (tous les magasins)."""
        self.is_valid()
        return (self.cleaned_data.get("q") or "").strip() if "q" not in self.errors else ""
