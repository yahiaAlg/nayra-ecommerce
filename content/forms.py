"""
content.forms

Spec 6.20 : la recherche du centre d'aide. Le filtrage en direct (troisième
usage d'AJAX) et le `?q=` d'un rechargement donnent le même résultat : tous
deux lisent ce champ. La correspondance (question, réponse ou catégorie,
sans casse) est faite par la vue / l'utilitaire de contenu, pas ici.
"""

from django import forms

from core.forms import StyledFormMixin


class FAQSearchForm(StyledFormMixin, forms.Form):
    q = forms.CharField(required=False, max_length=150, label="Rechercher dans le centre d'aide")

    def query(self):
        self.is_valid()
        return (self.cleaned_data.get("q") or "").strip() if "q" not in self.errors else ""
