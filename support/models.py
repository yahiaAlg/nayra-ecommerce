from django.conf import settings
from django.db import models


class ContactDepartment(models.TextChoices):
    SALES = "sales", "Ventes"
    SUPPORT = "support", "Support"
    PRESS = "press", "Presse"
    PARTNERSHIPS = "partnerships", "Partenariats"


class ContactMessage(models.Model):
    """
    Message envoyé depuis la page Aide ou la page Contact. Ce modèle *est*
    l'enregistrement persistant des deux points de contact.
    """

    department = models.CharField(
        "service", max_length=20, choices=ContactDepartment.choices, default=ContactDepartment.SUPPORT
    )
    name = models.CharField("nom", max_length=150)
    email = models.EmailField("e-mail")
    subject = models.CharField("objet", max_length=200, blank=True)
    message = models.TextField("message")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="contact_messages", verbose_name="utilisateur",
    )
    is_resolved = models.BooleanField("traité", default=False)
    created_at = models.DateTimeField("reçu le", auto_now_add=True)

    class Meta:
        verbose_name = "message de contact"
        verbose_name_plural = "messages de contact"
        ordering = ["-created_at"]

    def __str__(self):
        return f"[{self.get_department_display()}] {self.name} - {self.subject or self.message[:40]}"
