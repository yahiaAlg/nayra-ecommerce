from django.db import models
from django.utils.text import slugify


class SingletonContentModel(models.Model):
    """
    Base pour le texte d'une page qui doit avoir exactement une ligne (pk=1) —
    même schéma que core.models.CompanyInfo (save() / delete() / get_solo()),
    pour qu'Accueil, À propos, Support et la page 404 aient chacun une ligne
    éditable dans l'admin plutôt qu'une table qui grossit.
    Chaque champ a une vraie valeur par défaut : get_solo() n'a pas besoin de
    `defaults=` explicite, Django applique les défauts à la première création.
    """

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        pass  # singleton : configuration, pas une donnée supprimable

    @classmethod
    def get_solo(cls):
        obj, created = cls.objects.get_or_create(pk=1)
        if created:
            obj.refresh_from_db()  # les défauts flottants (19.00) redeviennent des Decimal : jamais float × Decimal
        return obj


class FAQCategory(models.TextChoices):
    ORDERS_DELIVERY = "orders_delivery", "Commandes et livraison"
    SIZES_CARE = "sizes_care", "Tailles et entretien"
    ALTERATIONS_SERVICE = "alterations_service", "Retouches et service"
    FITTINGS_PURCHASING = "fittings_purchasing", "Essayages et achats"


class FAQEntry(models.Model):
    """Contenu classé du Centre d'aide."""

    category = models.CharField("catégorie", max_length=30, choices=FAQCategory.choices)
    question = models.CharField("question", max_length=255)
    answer = models.TextField("réponse")
    sort_order = models.PositiveIntegerField("ordre", default=0)
    is_active = models.BooleanField("active", default=True)

    class Meta:
        verbose_name = "question fréquente"
        verbose_name_plural = "questions fréquentes"
        ordering = ["category", "sort_order", "id"]

    def __str__(self):
        return self.question


class Story(models.Model):
    """Article du Journal. Corps en texte brut, rendu avec retours à la ligne, jamais en HTML brut."""

    title = models.CharField("titre", max_length=200)
    slug = models.SlugField("identifiant URL", max_length=220, unique=True, blank=True)
    excerpt = models.CharField("extrait", max_length=300, blank=True)
    body = models.TextField("texte")
    cover_image = models.ImageField("image de couverture", upload_to="stories/", blank=True, null=True)
    published_at = models.DateTimeField("publié le", null=True, blank=True)
    is_published = models.BooleanField("publié", default=False)
    created_at = models.DateTimeField("créé le", auto_now_add=True)

    class Meta:
        verbose_name = "article du Journal"
        verbose_name_plural = "articles du Journal"
        ordering = ["-published_at", "-created_at"]

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.title)
        super().save(*args, **kwargs)


# ---------------------------------------------------------------------------
# Page d'accueil
# ---------------------------------------------------------------------------


class HomePageContent(SingletonContentModel):
    """Texte éditorial de l'accueil. Grilles de produits, catégories, bloc
    vedette et témoignages viennent de vraies lignes Product / Category /
    Review via content.views.home_view — seul le texte de marque, qui n'a pas
    d'autre modèle, vit ici."""

    hero_eyebrow = models.CharField("héros — sur-titre", max_length=60, default="Mode féminine algérienne")
    hero_title_line1 = models.CharField("héros — titre ligne 1", max_length=80, default="L'ÉLÉGANCE QUI")
    hero_title_line2 = models.CharField("héros — titre ligne 2", max_length=80, default="VOUS RESSEMBLE")
    hero_subtitle = models.TextField(
        "héros — sous-titre",
        default="Des coupes pensées pour vous, des tissus choisis avec soin et des retouches "
                "en magasin pour un tombé parfait. Livraison dans toute l'Algérie.",
    )
    hero_image = models.ImageField(
        "héros — image", upload_to="home/", blank=True, null=True,
        help_text="Facultatif. Par défaut, la photo du vêtement vedette.",
    )

    compare_eyebrow = models.CharField("comparateur — sur-titre", max_length=60, default="Côte à côte")
    compare_title = models.CharField("comparateur — titre", max_length=100, default="Comparer les pièces")
    compare_body = models.TextField(
        "comparateur — texte",
        default="Comparez jusqu'à 4 pièces côte à côte : longueur, matière, coupe et prix, "
                "pour trouver celle qui vous va.",
    )

    fitting_eyebrow = models.CharField("essayage — sur-titre", max_length=60, default="Essayez avant de choisir")
    fitting_title = models.CharField("essayage — titre", max_length=100, default="Essayez en magasin")
    fitting_body = models.TextField(
        "essayage — texte",
        default="Réservez un essayage gratuit dans l'un de nos {store_count} magasins à travers le pays. "
                "Nous mettons la pièce de côté pour vous.",
        help_text="Écrivez littéralement « {store_count} » là où le nombre réel de magasins doit apparaître.",
    )

    # -- Savoir-faire --
    craft_eyebrow = models.CharField("savoir-faire — sur-titre", max_length=60, default="Savoir-faire")
    craft_title_line1 = models.CharField("savoir-faire — titre ligne 1", max_length=60, default="CHAQUE POINT")
    craft_title_line2 = models.CharField("savoir-faire — titre ligne 2", max_length=60, default="COMPTE.")
    craft_body = models.TextField(
        "savoir-faire — texte",
        default="Matières contrôlées, finitions vérifiées et retouches sur mesure dans nos magasins : "
                "chaque pièce est préparée pour tomber juste.",
    )
    craft_image = models.ImageField(
        "savoir-faire — image", upload_to="home/", blank=True, null=True,
        help_text="Facultatif. Par défaut, la photo du vêtement vedette.",
    )

    # -- Bandeau cinématique --
    cine_title_line1 = models.CharField("bandeau — titre ligne 1", max_length=60, default="OSEZ")
    cine_title_line2 = models.CharField("bandeau — titre ligne 2", max_length=60, default="VOTRE STYLE.")
    cine_image = models.ImageField(
        "bandeau — image", upload_to="home/", blank=True, null=True,
        help_text="Affiche / arrière-plan. Par défaut, la photo du vêtement vedette.",
    )
    cine_video = models.FileField(
        "bandeau — vidéo", upload_to="home/video/", blank=True, null=True,
        help_text="Facultatif. Film MP4 en boucle muette derrière le bandeau. "
                  "Si vide, l'image du bandeau est affichée en statique.",
    )

    # -- Appel à l'action final --
    final_cta_title_line1 = models.CharField("appel final — titre ligne 1", max_length=60, default="VOTRE PROCHAINE")
    final_cta_title_line2 = models.CharField("appel final — titre ligne 2", max_length=60, default="TENUE VOUS ATTEND.")
    final_cta_body = models.TextField(
        "appel final — texte",
        default="Découvrez la collection, composez votre tenue et recevez-la où que vous soyez en Algérie.",
    )
    final_cta_image = models.ImageField(
        "appel final — image", upload_to="home/", blank=True, null=True,
        help_text="Facultatif. Par défaut, la photo du vêtement vedette.",
    )

    class Meta:
        verbose_name = "contenu de la page d'accueil"
        verbose_name_plural = "contenu de la page d'accueil"

    def __str__(self):
        return "Contenu de la page d'accueil"


class HomeHeroStat(models.Model):
    """Un chiffre clé du héros (rangée répétable)."""

    home = models.ForeignKey(HomePageContent, related_name="hero_stats", on_delete=models.CASCADE, verbose_name="accueil")
    value = models.CharField("valeur", max_length=30, help_text='Ex. : "58"')
    label = models.CharField("libellé", max_length=40, help_text='Ex. : "Wilayas desservies"')
    sort_order = models.PositiveIntegerField("ordre", default=0)

    class Meta:
        verbose_name = "chiffre clé du héros"
        verbose_name_plural = "chiffres clés du héros"
        ordering = ["sort_order", "id"]

    def __str__(self):
        return f"{self.value} {self.label}"


class HomeMarqueeItem(models.Model):
    """Un texte du bandeau défilant (rangée répétable)."""

    home = models.ForeignKey(HomePageContent, related_name="marquee_items", on_delete=models.CASCADE, verbose_name="accueil")
    text = models.CharField("texte", max_length=60)
    sort_order = models.PositiveIntegerField("ordre", default=0)

    class Meta:
        verbose_name = "texte du bandeau défilant"
        verbose_name_plural = "textes du bandeau défilant"
        ordering = ["sort_order", "id"]

    def __str__(self):
        return self.text


class HomeCarouselSlide(models.Model):
    """Une diapositive du carrousel (rangée répétable). Sans diapositive, le
    carrousel retombe sur la galerie du vêtement vedette."""

    home = models.ForeignKey(HomePageContent, related_name="carousel_slides", on_delete=models.CASCADE, verbose_name="accueil")
    image = models.ImageField("image", upload_to="home/carousel/")
    caption = models.CharField("légende", max_length=80, blank=True, help_text='Ex. : "Atelier · Détail"')
    sort_order = models.PositiveIntegerField("ordre", default=0)

    class Meta:
        verbose_name = "diapositive du carrousel"
        verbose_name_plural = "diapositives du carrousel"
        ordering = ["sort_order", "id"]

    def __str__(self):
        return self.caption or f"Diapositive n° {self.sort_order}"


class HomeShowcasePanel(models.Model):
    """Un panneau du défilement horizontal de présentation (rangée répétable)."""

    home = models.ForeignKey(HomePageContent, related_name="showcase_panels", on_delete=models.CASCADE, verbose_name="accueil")
    image = models.ImageField("image", upload_to="home/showcase/")
    title = models.CharField("titre", max_length=60, help_text='Ex. : "Un tombé parfait."')
    body = models.TextField("texte")
    sort_order = models.PositiveIntegerField("ordre", default=0)

    class Meta:
        verbose_name = "panneau de présentation"
        verbose_name_plural = "panneaux de présentation"
        ordering = ["sort_order", "id"]

    def __str__(self):
        return self.title


# ---------------------------------------------------------------------------
# Page À propos
# ---------------------------------------------------------------------------


class AboutPageContent(SingletonContentModel):
    """Texte éditorial d'À propos. Le nombre de pièces et de magasins reste
    calculé dans about_view, jamais stocké, pour ne jamais diverger du vrai
    catalogue ni du vrai réseau ; seuls les deux chiffres sans source sont du
    texte éditable — ils doivent être réels."""

    hero_eyebrow = models.CharField("héros — sur-titre", max_length=60, default="Notre histoire")
    hero_title_line1 = models.CharField("héros — titre ligne 1", max_length=80, default="HABILLER LES")
    hero_title_line2 = models.CharField("héros — titre ligne 2", max_length=80, default="FEMMES D'ICI")
    hero_subtitle = models.TextField(
        "héros — sous-titre",
        default="Nous créons des vêtements et des accessoires pour les femmes algériennes : "
                "des coupes élégantes, des matières soignées, un tombé juste.",
    )
    hero_image = models.ImageField(
        "héros — image", upload_to="about/", blank=True, null=True,
        help_text="Facultatif. Par défaut, la photo du vêtement vedette.",
    )

    mission_eyebrow = models.CharField("mission — sur-titre", max_length=60, default="La mission")
    mission_title = models.CharField("mission — titre", max_length=120, default="Le style n'a pas de taille unique.")
    mission_paragraph_1 = models.TextField(
        "mission — paragraphe 1",
        default="Nous sommes partis d'un constat : trouver une tenue élégante, bien coupée et "
                "accessible, avec un essayage et une retouche à portée de main, restait compliqué.",
    )
    mission_paragraph_2 = models.TextField(
        "mission — paragraphe 2",
        default="Chaque pièce est sélectionnée, contrôlée et préparée avec soin, puis livrée dans "
                "toute l'Algérie ou essayée dans l'un de nos magasins.",
    )
    mission_paragraph_3 = models.TextField(
        "mission — paragraphe 3",
        default="Nous croyons qu'une tenue réussie se compose : une pièce, ses options, "
                "les accessoires qui l'accompagnent — et un ourlet au bon endroit.",
    )
    mission_image = models.ImageField(
        "mission — image", upload_to="about/", blank=True, null=True,
        help_text="Facultatif. Par défaut, la photo du vêtement vedette.",
    )

    stats_eyebrow = models.CharField("chiffres — sur-titre", max_length=60, default="En chiffres")
    stats_title = models.CharField("chiffres — titre", max_length=100, default="En chiffres, 2026")
    clients_stat_value = models.CharField("chiffre clientes — valeur", max_length=20, default="10K+")
    clients_stat_label = models.CharField("chiffre clientes — libellé", max_length=40, default="Clientes en Algérie")
    quality_stat_value = models.CharField("chiffre qualité — valeur", max_length=20, default="100 %")
    quality_stat_label = models.CharField(
        "chiffre qualité — libellé", max_length=40, default="Pièces contrôlées avant expédition"
    )

    values_eyebrow = models.CharField("valeurs — sur-titre", max_length=60, default="Ce en quoi nous croyons")
    values_title = models.CharField("valeurs — titre", max_length=100, default="Nos valeurs")
    timeline_eyebrow = models.CharField("parcours — sur-titre", max_length=60, default="Le parcours")
    timeline_title = models.CharField("parcours — titre", max_length=100, default="Notre histoire en dates")
    team_eyebrow = models.CharField("équipe — sur-titre", max_length=60, default="Les personnes")
    team_title = models.CharField("équipe — titre", max_length=100, default="Direction")

    cta_eyebrow = models.CharField("appel — sur-titre", max_length=60, default="Rejoignez-nous")
    cta_title = models.CharField("appel — titre", max_length=100, default="Prête à composer votre tenue ?")
    cta_body = models.TextField(
        "appel — texte",
        default="Réservez un essayage dans le magasin le plus proche et découvrez le tombé par vous-même.",
    )

    class Meta:
        verbose_name = "contenu de la page À propos"
        verbose_name_plural = "contenu de la page À propos"

    def __str__(self):
        return "Contenu de la page À propos"


class ValueProp(models.Model):
    """Une valeur de marque (rangée répétable)."""

    about = models.ForeignKey(AboutPageContent, related_name="values", on_delete=models.CASCADE, verbose_name="page À propos")
    icon = models.CharField("icône", max_length=40, default="bx-heart", help_text='Classe Boxicons, ex. : "bx-heart"')
    title = models.CharField("titre", max_length=80)
    body = models.TextField("texte")
    sort_order = models.PositiveIntegerField("ordre", default=0)

    class Meta:
        verbose_name = "valeur"
        verbose_name_plural = "valeurs"
        ordering = ["sort_order", "id"]

    def __str__(self):
        return self.title


class TimelineEvent(models.Model):
    """Une date du parcours (rangée répétable)."""

    about = models.ForeignKey(AboutPageContent, related_name="timeline_events", on_delete=models.CASCADE, verbose_name="page À propos")
    year = models.CharField("année", max_length=10)
    title = models.CharField("titre", max_length=100)
    body = models.TextField("texte")
    sort_order = models.PositiveIntegerField("ordre", default=0)

    class Meta:
        verbose_name = "date du parcours"
        verbose_name_plural = "dates du parcours"
        ordering = ["sort_order", "id"]

    def __str__(self):
        return f"{self.year} — {self.title}"


class TeamMember(models.Model):
    """Un membre de la direction (rangée répétable)."""

    about = models.ForeignKey(AboutPageContent, related_name="team_members", on_delete=models.CASCADE, verbose_name="page À propos")
    name = models.CharField("nom", max_length=100)
    role = models.CharField("fonction", max_length=100)
    photo = models.ImageField("photo", upload_to="team/", blank=True, null=True)
    sort_order = models.PositiveIntegerField("ordre", default=0)

    class Meta:
        verbose_name = "membre de la direction"
        verbose_name_plural = "membres de la direction"
        ordering = ["sort_order", "id"]

    def __str__(self):
        return f"{self.name} — {self.role}"


# ---------------------------------------------------------------------------
# Support
# ---------------------------------------------------------------------------


class SupportPageContent(SingletonContentModel):
    """Texte du panneau de contact du Support / Centre d'aide. Téléphone et
    e-mail généraux restent sur core.CompanyInfo (source unique) ; seules les
    boîtes de service, les horaires et la note de délai n'ont pas d'autre foyer.
    Pas de chat en direct (hors périmètre)."""

    email_support = models.EmailField("e-mail support", default="support@nayra.dz")
    email_sales = models.EmailField("e-mail ventes", default="ventes@nayra.dz")
    email_response_note = models.CharField(
        "note de délai de réponse", max_length=120, default="Réponse sous 24 heures."
    )
    # La semaine de travail algérienne va du dimanche au jeudi.
    hours_text = models.CharField("horaires", max_length=80, default="Dim–Jeu 9h00–17h00")

    class Meta:
        verbose_name = "contenu de la page Support"
        verbose_name_plural = "contenu de la page Support"

    def __str__(self):
        return "Contenu de la page Support"


# ---------------------------------------------------------------------------
# Pages légales
# ---------------------------------------------------------------------------


class LegalDocument(models.Model):
    """Conditions générales / Politique de confidentialité. Le texte légal est un
    seul bloc éditorial : `body` contient tout le HTML entre l'en-tête de page
    et la fermeture (sommaire inclus). L'identité de l'entreprise est fusionnée
    par des champs `{legal_name}` (voir content.utils.merge_company_fields) pour
    qu'un changement d'adresse ou de NIF ne laisse jamais la page périmée."""

    slug = models.SlugField("identifiant URL", max_length=40, unique=True, help_text='Ex. : "terms", "privacy"')
    title = models.CharField("titre", max_length=100)
    last_updated = models.DateField("dernière mise à jour")
    body = models.TextField(
        "texte",
        help_text="HTML complet. Champs de fusion disponibles : {legal_name}, {trade_name}, "
                  "{street}, {postal_code}, {city}, {wilaya}, {vat_number}.",
    )

    class Meta:
        verbose_name = "document légal"
        verbose_name_plural = "documents légaux"
        ordering = ["slug"]

    def __str__(self):
        return self.title


# ---------------------------------------------------------------------------
# Page 404
# ---------------------------------------------------------------------------


class NotFoundPageContent(SingletonContentModel):
    """Titre et texte de la page 404. Les tuiles de liens rapides restent de la
    navigation structurelle, pas du contenu éditorial."""

    heading = models.CharField("titre", max_length=100, default="Cette page s'est démodée")
    body = models.TextField(
        "texte",
        default="La page que vous cherchez a disparu de la collection. Revenons à l'essentiel.",
    )

    class Meta:
        verbose_name = "contenu de la page 404"
        verbose_name_plural = "contenu de la page 404"

    def __str__(self):
        return "Contenu de la page 404"
