"""
support.views — page Contact (spéc. 6.20).

Le formulaire du centre d'aide (`content:support`) enregistre un message de la même façon ; la validation, le service par
défaut et le classement sous « Support » sont dans `support.forms`, l'alerte à l'équipe dans `support.signals`. La vue
pose `message.user`, redirige (PRG) et affiche un toast ; toute erreur devient un toast (P4).
"""
from django.contrib import messages
from django.shortcuts import redirect, render

from content.models import SupportPageContent
from core.forms import GENERIC_FORM_ERROR, flatten_errors

from .forms import ContactForm
from .models import ContactDepartment

MESSAGE_SENT = "Merci, votre message est bien reçu. Nous vous répondons dans les meilleurs délais."


def save_contact_message(request, form):
    """Enregistre le message d'un formulaire valide (contact ou centre d'aide), rattaché à la cliente connectée."""
    message = form.save(commit=False)
    if request.user.is_authenticated:
        message.user = request.user
    message.save()
    messages.success(request, MESSAGE_SENT)
    return message


def toast_form_errors(request, form):
    for message in flatten_errors(form) or [GENERIC_FORM_ERROR]:
        messages.error(request, message)


def contact_view(request):
    """Onglets de service Ventes / Support (défaut) / Presse / Partenariats : un seul actif à la fois."""
    if request.method == "POST":
        form = ContactForm(request.POST, user=request.user)
        if form.is_valid():
            save_contact_message(request, form)
            return redirect("support:contact")
        toast_form_errors(request, form)
        department = form["department"].value()
    else:
        department = request.GET.get("service")
        form = ContactForm(user=request.user, initial={"department": department} if department in ContactDepartment.values else None)

    return render(request, "support/contact.html", {
        "form": form,
        "active_department": department if department in ContactDepartment.values else ContactDepartment.SUPPORT,
        "departments": ContactDepartment.choices,
        "support": SupportPageContent.get_solo(),
    })
