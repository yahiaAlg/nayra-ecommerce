"""
accounts.forms

Spec 6.17 (onglets du compte) et 6.18 (connexion / inscription). Les règles
(force du mot de passe, connexion par e-mail, code postal) vivent dans
accounts.utils et core.utils ; ces formulaires les appellent.
"""

from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError

from core.constants import language_choices
from core.forms import StyledFormMixin, wilaya_field
from core.utils import validate_postal_code

from .models import Address, UserProfile
from .utils import (
    authenticate_by_email,
    generate_unique_username,
    split_full_name,
    validate_password_strength,
)

User = get_user_model()

LOGIN_ERROR = "Adresse e-mail ou mot de passe incorrect."  # un seul message générique (6.18)
_NAME_MAX = User._meta.get_field("first_name").max_length


class NewPasswordForm(StyledFormMixin, forms.Form):
    """
    BR-ACC-03, écrite une seule fois : mot de passe (critères listés tous ensemble) + confirmation. Inscription et
    réinitialisation en héritent : la même règle, les mêmes messages, la même liste de critères côté navigateur.
    """

    password = forms.CharField(
        label="Mot de passe", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        error_messages={"required": "Veuillez choisir un mot de passe."},
    )
    confirm_password = forms.CharField(
        label="Confirmer le mot de passe", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        error_messages={"required": "Veuillez confirmer votre mot de passe."},
    )

    def clean_password(self):
        password = self.cleaned_data["password"]
        try:
            validate_password_strength(password)
        except DjangoValidationError as exc:
            raise forms.ValidationError(exc.messages)  # tous les critères manquants, d'un coup
        return password

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get("password")
        confirm_password = cleaned_data.get("confirm_password")
        if password and confirm_password and password != confirm_password:
            self.add_error("confirm_password", "Les mots de passe ne correspondent pas.")
        return cleaned_data


class RegisterForm(NewPasswordForm):
    """
    Spec 6.18 : nom complet, e-mail (unique), mot de passe (critères listés
    tous ensemble), confirmation, « Recevoir les nouveautés » (défaut : non).
    Le nom d'utilisateur n'est jamais saisi : il est généré (P6, l'e-mail est
    l'identifiant de connexion).
    """

    field_order = ["full_name", "email", "password", "confirm_password", "marketing_opt_in"]

    full_name = forms.CharField(
        label="Nom complet", max_length=_NAME_MAX * 2,
        error_messages={"required": "Veuillez indiquer votre nom complet."},
    )
    email = forms.EmailField(
        label="Adresse e-mail",
        error_messages={"required": "Veuillez indiquer votre adresse e-mail.", "invalid": "Cette adresse e-mail n'est pas valide."},
    )
    marketing_opt_in = forms.BooleanField(label="Recevoir les nouveautés", required=False, initial=False)

    def clean_full_name(self):
        full_name = " ".join(self.cleaned_data["full_name"].split())
        first_name, last_name = split_full_name(full_name)
        if len(first_name) > _NAME_MAX or len(last_name) > _NAME_MAX:
            raise forms.ValidationError("Ce nom est trop long.")
        return full_name

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Un compte existe déjà avec cette adresse e-mail.")
        return email

    def save(self):
        """Crée l'utilisateur ; le profil est créé par accounts.signals (post_save synchrone)."""
        email = self.cleaned_data["email"]
        first_name, last_name = split_full_name(self.cleaned_data["full_name"])
        user = User.objects.create_user(
            username=generate_unique_username(email), email=email,
            password=self.cleaned_data["password"], first_name=first_name, last_name=last_name,
        )
        user.profile.marketing_opt_in = self.cleaned_data["marketing_opt_in"]
        user.profile.save(update_fields=["marketing_opt_in"])
        return user


class PasswordResetRequestForm(StyledFormMixin, forms.Form):
    """Mot de passe oublié : l'e-mail seul. Aucune vérification d'existence ici — la réponse ne doit rien révéler."""

    email = forms.EmailField(
        label="Adresse e-mail",
        error_messages={"required": "Veuillez indiquer votre adresse e-mail.", "invalid": "Cette adresse e-mail n'est pas valide."},
    )

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()


class SetNewPasswordForm(NewPasswordForm):
    """Réinitialisation : le nouveau mot de passe et sa confirmation (règle BR-ACC-03 héritée)."""


class LoginForm(StyledFormMixin, forms.Form):
    """
    Spec 6.18 : e-mail, mot de passe, « Rester connecté ». Identifiants
    erronés : un seul message, qu'il s'agisse d'un e-mail inconnu, d'un mauvais
    mot de passe ou d'un compte désactivé (rien ne révèle qu'un e-mail existe).
    `request` est requis : `authenticate_by_email` le transmet aux backends.
    """

    email = forms.EmailField(
        label="Adresse e-mail",
        error_messages={"required": "Veuillez indiquer votre adresse e-mail.", "invalid": "Cette adresse e-mail n'est pas valide."},
    )
    password = forms.CharField(
        label="Mot de passe", widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
        error_messages={"required": "Veuillez indiquer votre mot de passe."},
    )
    remember_me = forms.BooleanField(label="Rester connecté", required=False)

    def __init__(self, *args, request=None, **kwargs):
        self.request = request
        super().__init__(*args, **kwargs)
        self._user = None

    def clean(self):
        cleaned_data = super().clean()
        email, password = cleaned_data.get("email"), cleaned_data.get("password")
        if email and password:
            user = authenticate_by_email(self.request, email, password)
            if user is None:
                raise forms.ValidationError(LOGIN_ERROR)
            self._user = user
        return cleaned_data

    def get_user(self):
        return self._user


class ProfileForm(StyledFormMixin, forms.ModelForm):
    """
    Spec 6.17 Profil : prénom, nom, e-mail (unique), téléphone, date de
    naissance. À cheval sur User et UserProfile : les trois premiers champs
    sont déclarés ici et réécrits sur `instance.user` dans save().
    """

    first_name = forms.CharField(label="Prénom", max_length=_NAME_MAX, error_messages={"required": "Veuillez indiquer votre prénom."})
    last_name = forms.CharField(label="Nom", max_length=_NAME_MAX, error_messages={"required": "Veuillez indiquer votre nom."})
    email = forms.EmailField(label="Adresse e-mail", error_messages={"invalid": "Cette adresse e-mail n'est pas valide."})

    class Meta:
        model = UserProfile
        fields = ["phone", "date_of_birth"]
        widgets = {"date_of_birth": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}

    field_order = ["first_name", "last_name", "email", "phone", "date_of_birth"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        user = self.instance.user
        self.fields["first_name"].initial = user.first_name
        self.fields["last_name"].initial = user.last_name
        self.fields["email"].initial = user.email

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exclude(pk=self.instance.user_id).exists():
            raise forms.ValidationError("Un autre compte utilise déjà cette adresse e-mail.")
        return email

    def clean_date_of_birth(self):
        from django.utils import timezone

        value = self.cleaned_data.get("date_of_birth")
        if value and value >= timezone.localdate():
            raise forms.ValidationError("La date de naissance doit être dans le passé.")
        return value

    def save(self, commit=True):
        profile = super().save(commit=False)
        user = profile.user
        user.first_name = self.cleaned_data["first_name"]
        user.last_name = self.cleaned_data["last_name"]
        user.email = self.cleaned_data["email"]
        if commit:
            user.save(update_fields=["first_name", "last_name", "email"])
            profile.save()
        return profile


class PreferencesForm(StyledFormMixin, forms.ModelForm):
    """Spec 6.17 Préférences : trois bascules (défauts 6.17) et la langue d'interface, prise dans les langues actives."""

    preferred_language = forms.ChoiceField(
        label="Langue de l'interface", choices=language_choices,
        error_messages={"invalid_choice": "Cette langue n'est pas proposée."},
    )

    class Meta:
        model = UserProfile
        fields = ["order_notifications_opt_in", "marketing_opt_in", "promo_opt_in", "preferred_language"]
        labels = {
            "order_notifications_opt_in": "Notifications de commande",
            "marketing_opt_in": "Nouveautés produits",
            "promo_opt_in": "Offres promotionnelles",
        }


class AddressForm(StyledFormMixin, forms.ModelForm):
    """
    Spec 6.17 Adresses : même règle de code postal que la livraison
    (core.utils.validate_postal_code : 5 chiffres, deux premiers = wilaya).
    `user` est posé par la vue ; le modèle ne garde qu'une adresse par défaut.
    """

    wilaya = wilaya_field()

    class Meta:
        model = Address
        fields = ["label", "street", "city", "postal_code", "wilaya", "is_default"]
        labels = {"street": "Adresse", "city": "Commune / ville", "is_default": "Adresse par défaut"}
        error_messages = {
            "street": {"required": "Veuillez indiquer l'adresse."},
            "city": {"required": "Veuillez indiquer la commune."},
            "postal_code": {"required": "Veuillez indiquer le code postal."},
        }

    def clean(self):
        cleaned_data = super().clean()
        postal_code = cleaned_data.get("postal_code")
        if postal_code:
            try:
                cleaned_data["postal_code"] = validate_postal_code(postal_code, cleaned_data.get("wilaya"))
            except DjangoValidationError as exc:
                self.add_error("postal_code", exc)
        return cleaned_data
