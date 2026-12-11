"""
support.forms

Spec 6.20. Deux formulaires, un seul modèle (ContactMessage) :

  - ContactForm : la page Contact, avec ses onglets de service (Ventes,
    Support par défaut, Presse, Partenariats). `department` voyage dans un
    champ caché que l'onglet actif remplit ;
  - HelpContactForm : le formulaire embarqué du centre d'aide. Il n'a pas de
    champ de service et classe le message sous « Support » (piège P11 : un
    champ obligatoire du modèle absent du formulaire embarqué le rendait
    impossible à envoyer).

Valider crée un vrai message, prévient l'équipe (support.signals) et la vue
redirige (Post-Redirect-Get) avec un toast. `user` est posé par la vue.
"""

from django import forms

from core.forms import StyledFormMixin, user_contact_initial

from .models import ContactDepartment, ContactMessage

_FIELD_ERRORS = {
    "name": {"required": "Veuillez indiquer votre nom."},
    "email": {"required": "Veuillez indiquer votre adresse e-mail.", "invalid": "Cette adresse e-mail n'est pas valide."},
    "message": {"required": "Veuillez écrire votre message."},
}


class ContactForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = ContactMessage
        fields = ["department", "name", "email", "subject", "message"]
        labels = {"department": "Service", "name": "Nom complet", "email": "Adresse e-mail", "subject": "Objet", "message": "Message"}
        widgets = {"department": forms.HiddenInput, "message": forms.Textarea(attrs={"rows": 5})}
        error_messages = {**_FIELD_ERRORS, "department": {"invalid_choice": "Ce service n'existe pas."}}

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if "department" in self.fields:  # absent du formulaire du centre d'aide
            self.fields["department"].required = False  # champ absent : onglet par défaut (Support)
            self.fields["department"].initial = ContactDepartment.SUPPORT
        if not self.is_bound and user is not None and user.is_authenticated:
            initial = user_contact_initial(user)
            self.initial.setdefault("name", f"{initial['first_name']} {initial['last_name']}".strip())
            self.initial.setdefault("email", initial["email"])

    def clean_department(self):
        return self.cleaned_data.get("department") or ContactDepartment.SUPPORT


class HelpContactForm(ContactForm):
    """Formulaire du centre d'aide : nom, e-mail, objet, message ; toujours classé « Support »."""

    class Meta(ContactForm.Meta):
        fields = ["name", "email", "subject", "message"]
        widgets = {"message": forms.Textarea(attrs={"rows": 5})}

    def save(self, commit=True):
        message = super().save(commit=False)
        message.department = ContactDepartment.SUPPORT
        if commit:
            message.save()
        return message
