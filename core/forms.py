"""
core.forms

Briques communes aux formulaires. Les règles métier vivent dans les `utils`
(une seule fois) ; ici, seulement ce que tous les formulaires partagent :

  - le style du design system (`.form-control`, `.form-select`, `.is-invalid`),
    appliqué par `StyledFormMixin` pour que les gabarits n'aient rien à ajouter ;
  - `flatten_errors` : la liste plate des messages, pour l'affichage en toasts
    (piège P4 : une erreur de champ ne doit jamais être avalée en silence) ;
  - `SkipDuplicateModelErrorsMixin` : le `clean()` du modèle ne répète pas une
    erreur d'un champ déjà refusé par le formulaire ;
  - `wilaya_field` : « 16 – Alger », wilayas actives seulement, relue à chaque
    rendu (une wilaya retirée disparaît sans redémarrage) ;
  - `user_contact_initial` : pré-remplissage « cliente connectée » (6.9, 6.12).
"""

from django import forms
from django.core.exceptions import ValidationError

from .constants import wilaya_choices

GENERIC_FORM_ERROR = "Veuillez corriger les erreurs."
WILAYA_INVALID_MESSAGE = "Cette wilaya n'est pas desservie. Choisissez-en une dans la liste."
PHONE_PLACEHOLDER = "05 50 12 34 56"  # design system : champ libre, aucun contrôle de format


# -- Style ------------------------------------------------------------------

class StyledFormMixin:
    """
    Pose les classes du design system sur chaque widget, à l'instanciation.
    Les cases à cocher et les boutons radio gardent leurs classes propres (le
    gabarit les habille en tuiles). Un champ en erreur reçoit `.is-invalid`
    après validation, pas avant.
    """

    _UNSTYLED_WIDGETS = (forms.CheckboxInput, forms.RadioSelect, forms.CheckboxSelectMultiple, forms.HiddenInput)
    _PHONE_FIELD_NAMES = {"phone", "contact_phone", "guest_phone"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            widget = field.widget
            if isinstance(widget, self._UNSTYLED_WIDGETS):
                continue
            css = "form-select" if isinstance(widget, (forms.Select, forms.SelectMultiple)) else "form-control"
            widget.attrs["class"] = f"{widget.attrs.get('class', '')} {css}".strip()
            if name in self._PHONE_FIELD_NAMES:
                widget.attrs.setdefault("type", "tel")
                widget.attrs.setdefault("inputmode", "numeric")
                widget.attrs.setdefault("placeholder", PHONE_PLACEHOLDER)
                widget.attrs.setdefault("autocomplete", "tel")

    def full_clean(self):
        super().full_clean()
        if self.is_bound:
            for name in self.errors:
                widget = self.fields[name].widget if name in self.fields else None
                if widget is not None and not isinstance(widget, self._UNSTYLED_WIDGETS):
                    widget.attrs["class"] = f"{widget.attrs.get('class', '')} is-invalid".strip()


class SkipDuplicateModelErrorsMixin:
    """
    Pour les ModelForm dont le modèle a un `clean()` : si le formulaire a déjà
    refusé un champ, l'erreur que le modèle lèverait sur ce même champ est
    écartée (sinon la date « au plus tôt demain » s'afficherait deux fois, une
    fois par couche). Les erreurs du modèle sur des champs sains passent.
    """

    def _update_errors(self, errors):
        error_dict = getattr(errors, "error_dict", None)
        if error_dict:
            kept = {field: errs for field, errs in error_dict.items() if field not in self._errors}
            if not kept:
                return
            errors = ValidationError(kept)
        super()._update_errors(errors)


# -- Erreurs -> toasts (P4) --------------------------------------------------

def flatten_errors(form):
    """
    Tous les messages d'un formulaire invalide, dans l'ordre des champs, sans
    doublon : la vue en fait des toasts (spéc. 5.4). Jamais de nom de champ
    technique dans le message : chaque règle écrit sa phrase complète.
    """
    messages, seen = [], set()
    for errors in form.errors.values():
        for message in errors:
            if message not in seen:
                seen.add(message)
                messages.append(str(message))
    return messages


# -- Wilaya ------------------------------------------------------------------

def _wilaya_labelled_choices():
    return [("", "Choisissez une wilaya")] + [(code, f"{code} – {name}") for code, name in wilaya_choices()]


def wilaya_field(**kwargs):
    """Champ de choix des wilayas actives (code et nom, 6.9 / 6.17). `choices` est un callable : relu à chaque rendu."""
    kwargs.setdefault("label", "Wilaya")
    error_messages = kwargs.pop("error_messages", {})
    error_messages.setdefault("invalid_choice", WILAYA_INVALID_MESSAGE)
    error_messages.setdefault("required", "Veuillez choisir une wilaya.")
    return forms.ChoiceField(choices=_wilaya_labelled_choices, error_messages=error_messages, **kwargs)


# -- Pré-remplissage ---------------------------------------------------------

def user_contact_initial(user):
    """Valeurs initiales prénom / nom / e-mail / téléphone d'une cliente connectée ; {} pour une invitée."""
    if user is None or not getattr(user, "is_authenticated", False):
        return {}
    profile = getattr(user, "profile", None)
    return {
        "first_name": user.first_name,
        "last_name": user.last_name,
        "email": user.email,
        "phone": getattr(profile, "phone", "") or "",
    }
