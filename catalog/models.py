import os

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils.text import slugify

from catalog.video import VIDEO_FILE_EXTENSIONS, mime_type_for, parse_video_url

# Un film produit téléversé est la chose la plus lourde qu'un admin puisse
# déposer sur ce serveur : le plafond est donc explicite. 200 Mo suffisent pour
# deux minutes de 1080p ; au-delà, un lien YouTube / Vimeo est prévu.
PRODUCT_VIDEO_MAX_BYTES = 200 * 1024 * 1024
PRODUCT_VIDEO_CONTENT_TYPES = (
    "video/mp4", "video/webm", "video/ogg", "video/quicktime", "video/x-m4v",
)


def validate_product_video(upload):
    """
    Refuse tout ce qu'un navigateur ne pourrait pas lire, ou trop lourd.
    L'extension ET le type de contenu déclaré sont contrôlés (comme pour les
    justificatifs de paiement) : aucun n'est fiable seul, mais exiger les deux
    bloque l'archive renommée en .mp4. Téléversement réservé à l'admin.
    """
    extension = os.path.splitext(upload.name)[1].lower()
    if extension not in VIDEO_FILE_EXTENSIONS:
        raise ValidationError(
            "Téléversez un fichier vidéo (%(allowed)s). Les fichiers « %(ext)s » ne sont pas acceptés.",
            params={"allowed": ", ".join(VIDEO_FILE_EXTENSIONS), "ext": extension or "inconnu"},
        )
    content_type = getattr(upload, "content_type", None)
    if content_type and content_type not in PRODUCT_VIDEO_CONTENT_TYPES:
        raise ValidationError("Ce fichier ne ressemble pas à une vidéo.")
    if upload.size and upload.size > PRODUCT_VIDEO_MAX_BYTES:
        raise ValidationError(
            "Ce fichier fait %(size).0f Mo. Les films produit doivent faire moins de %(limit)s Mo — "
            "pour plus long, collez un lien YouTube ou Vimeo.",
            params={"size": upload.size / (1024 * 1024), "limit": PRODUCT_VIDEO_MAX_BYTES // (1024 * 1024)},
        )


def product_video_upload_to(instance, filename):
    """media/products/video/<slug>/<fichier> — un dossier par produit."""
    return f"products/video/{instance.slug or 'unsorted'}/{filename}"


def _format_da(amount):
    """Format local minimal pour les __str__ (le filtre de gabarit vit ailleurs)."""
    return f"{amount:,.0f} DA".replace(",", "\u202f")


# Plafond de la liste « Comparer » (spécification 6.6) : appliqué à l'ajout et à la fusion.
COMPARE_LIMIT = 4


class ProductType(models.TextChoices):
    CLOTHING = "clothing", "Vêtement"
    ACCESSORY = "accessory", "Accessoire"


class Badge(models.TextChoices):
    BEST_SELLER = "best_seller", "Meilleure vente"
    NEW = "new", "Nouveau"
    SALE = "sale", "Soldes"
    LIMITED = "limited", "Série limitée"


class AvailabilityStatus(models.TextChoices):
    IN_STOCK = "in_stock", "En stock"
    LOW_STOCK = "low_stock", "Stock limité"
    OUT_OF_STOCK = "out_of_stock", "Épuisé"
    PRE_ORDER = "pre_order", "Précommande"


class Category(models.Model):
    """Catégorie de vêtements ou d'accessoires — éditable dans l'admin, pas une
    liste figée dans le code, pour en ajouter sans déploiement."""

    name = models.CharField("nom", max_length=100)
    slug = models.SlugField("identifiant URL", max_length=120, unique=True, blank=True)
    product_type = models.CharField("type de produit", max_length=20, choices=ProductType.choices)
    is_active = models.BooleanField("active", default=True)

    class Meta:
        verbose_name = "catégorie"
        verbose_name_plural = "catégories"
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["name", "product_type"], name="unique_category_name_per_type"),
        ]

    def __str__(self):
        return f"{self.name} ({self.get_product_type_display()})"

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)


class Product(models.Model):
    """
    Un article du catalogue — vêtement ou accessoire.

    - BR-CAT-01 : le slug est unique, sûr pour une URL, et immuable dès qu'une
      commande référence le produit (voir `clean()`).
    - BR-CAT-02/03 : les produits ne sont jamais supprimés, seulement
      désactivés ; un produit inactif reste résolvable pour l'historique mais
      disparaît des listes, de la recherche et de « Composer ma tenue ».
    - BR-CAT-06 : publier exige nom, catégorie, prix et au moins une image
      (contrôlé côté admin, l'image étant dans un modèle lié).
    - BR-CAT-07 : le stock n'est jamais négatif (PositiveIntegerField).
    - Le stock est tenu **par produit**, pas par couleur / taille.
    """

    slug = models.SlugField("identifiant URL", max_length=140, unique=True)
    name = models.CharField("nom", max_length=200)
    product_type = models.CharField("type de produit", max_length=20, choices=ProductType.choices)
    category = models.ForeignKey(
        Category, on_delete=models.PROTECT, related_name="products", verbose_name="catégorie"
    )
    price = models.DecimalField("prix (DA, avant TVA)", max_digits=10, decimal_places=2)
    old_price = models.DecimalField(
        "ancien prix (DA)", max_digits=10, decimal_places=2, null=True, blank=True,
        help_text="Facultatif ; s'il est renseigné, il est affiché barré pour signaler une promotion.",
    )
    description = models.TextField("description", blank=True)
    features = models.JSONField(
        "points forts", default=list, blank=True, help_text="Liste ordonnée de puces."
    )
    stock_quantity = models.PositiveIntegerField("stock", default=0)
    low_stock_threshold = models.PositiveIntegerField("seuil de stock bas", default=5)
    is_pre_order = models.BooleanField(
        "précommande", default=False, help_text="Marque ce produit en précommande plutôt qu'en stock."
    )
    is_returnable = models.BooleanField(
        "retour possible", default=True,
        help_text="Décochez pour une pièce non retournable (sous-vêtement, pièce sur mesure…) : "
                  "elle n'apparaît pas dans les demandes de retour (BR-RET-03).",
    )
    badge = models.CharField("badge", max_length=20, choices=Badge.choices, blank=True)
    rating_cached = models.DecimalField(
        "note (cache)", max_digits=3, decimal_places=2, default=0,
        help_text="Note affichée en repli tant qu'aucun avis approuvé n'existe.",
    )
    review_count_cached = models.PositiveIntegerField("nombre d'avis (cache)", default=0)

    # -- Film produit facultatif (vêtements uniquement) --------------------
    # Deux champs, une fonctionnalité : le film est déjà sur YouTube / Vimeo
    # (coller le lien) ou c'est un fichier sans hébergement (le téléverser).
    # Si les deux sont remplis, le fichier téléversé gagne — voir `video_source`.
    video_trailer_url = models.URLField(
        "lien vidéo (YouTube / Vimeo)", blank=True,
        help_text="Vêtements uniquement. Collez un lien YouTube, Vimeo ou un fichier vidéo direct. "
                  "Ignoré si un fichier vidéo est téléversé ci-dessous.",
    )
    video_file = models.FileField(
        "fichier vidéo (téléversement)", upload_to=product_video_upload_to, blank=True,
        validators=[validate_product_video],
        help_text=f"Vêtements uniquement. Facultatif. MP4 ou WebM, moins de "
                  f"{PRODUCT_VIDEO_MAX_BYTES // (1024 * 1024)} Mo. Prioritaire sur le lien ci-dessus.",
    )
    video_poster = models.ImageField(
        "affiche de la vidéo", upload_to="products/video/posters/", blank=True,
        help_text="Image facultative affichée avant la lecture d'un fichier téléversé. "
                  "Par défaut, la première photo du produit. Inutile pour YouTube / Vimeo.",
    )

    is_active = models.BooleanField("actif", default=True)
    created_at = models.DateTimeField("créé le", auto_now_add=True)
    updated_at = models.DateTimeField("mis à jour le", auto_now=True)

    class Meta:
        verbose_name = "produit"
        verbose_name_plural = "produits"
        ordering = ["-created_at"]

    def __str__(self):
        return self.name

    def clean(self):
        if self.product_type == ProductType.ACCESSORY and self.video_trailer_url:
            raise ValidationError({"video_trailer_url": "Seuls les vêtements peuvent avoir un film produit."})
        if self.product_type == ProductType.ACCESSORY and self.video_file:
            raise ValidationError({"video_file": "Seuls les vêtements peuvent avoir un film produit."})
        # Détecté ici plutôt que d'afficher une boîte vide : une chaîne, une
        # playlist ou une page qui *contient* une vidéo semblent valides dans un
        # champ texte et n'affichent rien dans un iframe.
        if self.video_trailer_url and not parse_video_url(self.video_trailer_url)[0]:
            raise ValidationError({
                "video_trailer_url":
                    "Ce lien n'est pas une vidéo intégrable. Utilisez l'URL d'une vidéo YouTube ou Vimeo, "
                    "ou un lien direct vers un fichier vidéo (" + ", ".join(VIDEO_FILE_EXTENSIONS) + ").",
            })
        if self.pk and self.order_items.exists():
            original_slug = Product.objects.filter(pk=self.pk).values_list("slug", flat=True).first()
            if original_slug and original_slug != self.slug:
                raise ValidationError(
                    {"slug": "L'identifiant URL est immuable dès qu'une commande référence ce produit (BR-CAT-01)."}
                )

    @property
    def is_clothing(self):
        return self.product_type == ProductType.CLOTHING

    @property
    def is_accessory(self):
        return self.product_type == ProductType.ACCESSORY

    @property
    def availability_status(self):
        """Dérivé, jamais stocké — ne peut pas dériver du stock réel."""
        if self.is_pre_order:
            # Une pièce en précommande se vend même à stock 0 (le panier et la commande l'acceptent déjà) :
            # le drapeau passe avant le stock, sinon la boutique la ferait disparaître du filtre « Précommande ».
            return AvailabilityStatus.PRE_ORDER
        if self.stock_quantity == 0:
            return AvailabilityStatus.OUT_OF_STOCK
        if self.stock_quantity <= self.low_stock_threshold:
            return AvailabilityStatus.LOW_STOCK
        return AvailabilityStatus.IN_STOCK

    @property
    def availability_css_class(self):
        """
        Le design system définit exactement trois classes de badge —
        `.in-stock` / `.pre-order` / `.out-stock` — pour quatre valeurs d'état.
        Les gabarits affichent cette propriété directement (jamais de chaîne
        `{% if %}`) : STOCK LIMITÉ rejoint le traitement « encore achetable »
        d'EN STOCK, comme le regroupement de disponibilité des filtres.
        """
        return {
            AvailabilityStatus.IN_STOCK: "in-stock",
            AvailabilityStatus.LOW_STOCK: "in-stock",
            AvailabilityStatus.PRE_ORDER: "pre-order",
            AvailabilityStatus.OUT_OF_STOCK: "out-stock",
        }[self.availability_status]

    @property
    def is_sold_out(self):
        """Épuisé : la carte n'offre alors aucune action d'ajout (un pré-ordre reste vendable même à stock 0)."""
        return self.availability_status == AvailabilityStatus.OUT_OF_STOCK

    @property
    def availability_label(self):
        """Libellé affiché (design system 2) : « Plus que {n} » en stock limité, car la pièce reste achetable."""
        status = self.availability_status
        if status == AvailabilityStatus.LOW_STOCK:
            return f"Plus que {self.stock_quantity}"
        return status.label

    @property
    def video_source(self):
        """
        Tout ce dont le gabarit a besoin pour afficher le film, ou None.
        Dict : `kind` ("file", "youtube", "vimeo"), `url`, `mime`, `poster`.
        Une seule propriété : « qui gagne quand les deux champs sont remplis »
        est tranché ici, pas dans le gabarit.
        """
        if not self.is_clothing:
            return None
        if self.video_file:
            first_image = self.images.first()
            poster = self.video_poster.url if self.video_poster else (
                first_image.image.url if first_image else ""
            )
            return {"kind": "file", "url": self.video_file.url, "mime": mime_type_for(self.video_file.name), "poster": poster}
        kind, url = parse_video_url(self.video_trailer_url)
        if not kind:
            return None
        if kind == "file":
            return {"kind": "file", "url": url, "mime": mime_type_for(url), "poster": ""}
        return {"kind": kind, "url": url, "mime": "", "poster": ""}

    @property
    def has_video(self):
        return self.video_source is not None

    @property
    def average_rating(self):
        """Moyenne des avis approuvés, avec repli sur rating_cached."""
        return self.rating_cached

    def refresh_rating_cache(self):
        """
        Recalcule rating_cached / review_count_cached à partir des avis
        approuvés. Appelée par catalog.signals à chaque enregistrement ou
        suppression d'un avis (BR-REV-03). Utilise update() pour ne pas
        déclencher les signaux de Product.
        """
        from decimal import Decimal

        from django.db.models import Avg, Count

        agg = self.reviews.filter(is_approved=True).aggregate(avg=Avg("rating"), n=Count("id"))
        count = agg["n"] or 0
        average = Decimal(str(round(float(agg["avg"]), 2))) if count else Decimal("0")
        Product.objects.filter(pk=self.pk).update(rating_cached=average, review_count_cached=count)
        self.rating_cached, self.review_count_cached = average, count


class ProductColor(models.Model):
    """Couleur proposée — valeur d'affichage et de filtre ; ne porte aucun stock."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="colors", verbose_name="produit")
    name = models.CharField("nom", max_length=50)
    hex_value = models.CharField("valeur hexadécimale", max_length=7, help_text="Ex. : #1A1A1A")

    class Meta:
        verbose_name = "couleur"
        verbose_name_plural = "couleurs"
        ordering = ["id"]

    def __str__(self):
        return f"{self.product.name} - {self.name}"


class ProductSize(models.Model):
    """Taille d'un produit dimensionné : vêtements et chaussures (BR-CAT-05)."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="sizes", verbose_name="produit")
    label = models.CharField("libellé", max_length=20, help_text='Ex. : "M", "42"')
    sort_order = models.PositiveIntegerField("ordre", default=0)

    class Meta:
        verbose_name = "taille"
        verbose_name_plural = "tailles"
        ordering = ["sort_order", "id"]

    def __str__(self):
        return f"{self.product.name} - {self.label}"


class OptionGroup(models.Model):
    """Groupe de personnalisation — vêtements uniquement : Doublure, Longueur,
    Broderie… (BR-CAT-05)."""

    product = models.ForeignKey(
        Product, on_delete=models.CASCADE, related_name="option_groups", verbose_name="produit"
    )
    name = models.CharField("nom", max_length=50, help_text="Ex. : Doublure, Longueur, Broderie")
    sort_order = models.PositiveIntegerField("ordre", default=0)

    class Meta:
        verbose_name = "groupe de personnalisation"
        verbose_name_plural = "groupes de personnalisation"
        ordering = ["sort_order", "id"]

    def __str__(self):
        return f"{self.product.name} - {self.name}"

    def clean(self):
        if self.product_id and self.product.product_type != ProductType.CLOTHING:
            raise ValidationError("Les groupes de personnalisation ne sont possibles que pour les vêtements (BR-CAT-05).")

    def has_default_option(self):
        """BR-CAT-04 : chaque groupe exige au moins une option par défaut."""
        return self.options.filter(is_default=True).exists()


class Option(models.Model):
    option_group = models.ForeignKey(
        OptionGroup, on_delete=models.CASCADE, related_name="options", verbose_name="groupe"
    )
    label = models.CharField("libellé", max_length=100)
    price_delta = models.DecimalField("supplément de prix (DA)", max_digits=10, decimal_places=2, default=0)
    is_default = models.BooleanField("par défaut", default=False)
    sort_order = models.PositiveIntegerField("ordre", default=0)

    class Meta:
        verbose_name = "option"
        verbose_name_plural = "options"
        ordering = ["sort_order", "id"]

    def __str__(self):
        delta = f"+{_format_da(self.price_delta)}" if self.price_delta else "Inclus"
        return f"{self.option_group.name} : {self.label} ({delta})"


class ProductImage(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="images", verbose_name="produit")
    image = models.ImageField("image", upload_to="products/")
    alt_text = models.CharField("texte alternatif", max_length=200, blank=True)
    sort_order = models.PositiveIntegerField("ordre", default=0)

    class Meta:
        verbose_name = "image du produit"
        verbose_name_plural = "images du produit"
        ordering = ["sort_order", "id"]

    def __str__(self):
        return f"{self.product.name} image n° {self.sort_order}"


class ProductSpec(models.Model):
    """Attributs clé / valeur : Composition, Coupe, Longueur (cm), Matière, Entretien, Occasion…"""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="specs", verbose_name="produit")
    key = models.CharField("caractéristique", max_length=100)
    value = models.CharField("valeur", max_length=200)
    sort_order = models.PositiveIntegerField("ordre", default=0)

    class Meta:
        verbose_name = "caractéristique"
        verbose_name_plural = "caractéristiques"
        ordering = ["sort_order", "id"]
        constraints = [
            models.UniqueConstraint(fields=["product", "key"], name="unique_spec_key_per_product"),
        ]

    def __str__(self):
        return f"{self.product.name} - {self.key} : {self.value}"


class RelatedProduct(models.Model):
    """Vente croisée auto-référencée « Vous aimerez aussi »."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="related_to", verbose_name="produit")
    related_product = models.ForeignKey(
        Product, on_delete=models.CASCADE, related_name="related_from", verbose_name="produit associé"
    )
    sort_order = models.PositiveIntegerField("ordre", default=0)

    class Meta:
        verbose_name = "produit associé"
        verbose_name_plural = "produits associés"
        ordering = ["sort_order", "id"]
        constraints = [
            models.UniqueConstraint(fields=["product", "related_product"], name="unique_related_product_pair"),
        ]

    def clean(self):
        if self.product_id == self.related_product_id:
            raise ValidationError("Un produit ne peut pas être associé à lui-même.")

    def __str__(self):
        return f"{self.product.name} -> {self.related_product.name}"


class RecommendedAccessory(models.Model):
    """
    Vente croisée vêtement -> accessoire. Alimente l'étape finale de « Composer
    ma tenue » (liste multi-sélection des accessoires recommandés pour la pièce
    choisie) et « Complétez la tenue » sur la fiche produit.
    """

    clothing = models.ForeignKey(
        Product, on_delete=models.CASCADE, related_name="recommended_accessories", verbose_name="vêtement"
    )
    accessory = models.ForeignKey(
        Product, on_delete=models.CASCADE, related_name="recommended_for_clothing", verbose_name="accessoire"
    )
    sort_order = models.PositiveIntegerField("ordre", default=0)

    class Meta:
        verbose_name = "accessoire recommandé"
        verbose_name_plural = "accessoires recommandés"
        ordering = ["sort_order", "id"]
        constraints = [
            models.UniqueConstraint(fields=["clothing", "accessory"], name="unique_recommended_accessory_pair"),
        ]

    def clean(self):
        if self.clothing_id and self.clothing.product_type != ProductType.CLOTHING:
            raise ValidationError({"clothing": "Doit être un vêtement."})
        if self.accessory_id and self.accessory.product_type != ProductType.ACCESSORY:
            raise ValidationError({"accessory": "Doit être un accessoire."})

    def __str__(self):
        return f"{self.clothing.name} -> {self.accessory.name}"


class Review(models.Model):
    """Un avis par cliente et par produit (BR-REV-01) ; la note seule suffit."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="reviews", verbose_name="produit")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="reviews", verbose_name="utilisatrice",
    )
    author_name = models.CharField("auteure", max_length=100)
    rating = models.PositiveSmallIntegerField("note", validators=[MinValueValidator(1), MaxValueValidator(5)])
    title = models.CharField("titre", max_length=150, blank=True)
    body = models.TextField("avis", blank=True)
    is_approved = models.BooleanField("approuvé", default=True)
    is_verified_purchase = models.BooleanField(
        "achat vérifié", default=False,
        help_text="Vrai quand l'auteure a réellement acheté ce produit ; calculé côté serveur (BR-REV-02).",
    )
    created_at = models.DateTimeField("publié le", auto_now_add=True)
    updated_at = models.DateTimeField("mis à jour le", auto_now=True)

    class Meta:
        verbose_name = "avis"
        verbose_name_plural = "avis"
        ordering = ["-created_at"]

    def clean(self):
        if self.rating is not None and not (1 <= self.rating <= 5):  # None : champ déjà refusé en amont (formulaire)
            raise ValidationError({"rating": "La note doit être un entier entre 1 et 5."})

    def __str__(self):
        return f"{self.product.name} - {self.rating} étoiles par {self.author_name}"


class Favorites(models.Model):
    """
    Liste de favoris, réelle et persistante. Même schéma session-invitée /
    compte que Cart (BR-CART-02) : liée à la session pour une visiteuse, au
    compte pour une cliente. À la connexion, la liste de session est fusionnée
    dans celle du compte (voir catalog/signals.py ; BR-CART-03).
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True,
        related_name="favorites", verbose_name="utilisatrice",
    )
    session_key = models.CharField("clé de session", max_length=40, null=True, blank=True, db_index=True)
    created_at = models.DateTimeField("créé le", auto_now_add=True)
    updated_at = models.DateTimeField("mis à jour le", auto_now=True)

    class Meta:
        verbose_name = "liste de favoris"
        verbose_name_plural = "listes de favoris"
        constraints = [
            models.UniqueConstraint(
                fields=["session_key"], condition=models.Q(user__isnull=True), name="unique_guest_favorites_session",
            ),
        ]

    def __str__(self):
        return f"Favoris n° {self.pk} ({self.user or self.session_key})"

    def clean(self):
        if not self.user_id and not self.session_key:
            raise ValidationError("Une liste de favoris doit appartenir à une utilisatrice ou à une session visiteuse.")

    @property
    def product_ids(self):
        return list(self.items.values_list("product_id", flat=True))


class FavoriteItem(models.Model):
    favorites = models.ForeignKey(Favorites, on_delete=models.CASCADE, related_name="items", verbose_name="favoris")
    product = models.ForeignKey(
        Product, on_delete=models.CASCADE, related_name="favorited_by", verbose_name="produit"
    )
    added_at = models.DateTimeField("ajouté le", auto_now_add=True)

    class Meta:
        verbose_name = "favori"
        verbose_name_plural = "favoris"
        ordering = ["-added_at"]
        constraints = [
            models.UniqueConstraint(fields=["favorites", "product"], name="unique_favorite_line"),
        ]

    def __str__(self):
        return f"{self.product.name} dans les favoris n° {self.favorites_id}"


class Compare(models.Model):
    """
    Liste de comparaison, même schéma que Favorites. Le plafond de 4 vêtements
    est appliqué là où l'on ajoute (catalog.views.compare_toggle_view), pas ici,
    pour qu'un import en masse ou une édition admin ne soit pas bloqué par une
    contrainte de base.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True,
        related_name="compare", verbose_name="utilisatrice",
    )
    session_key = models.CharField("clé de session", max_length=40, null=True, blank=True, db_index=True)
    created_at = models.DateTimeField("créé le", auto_now_add=True)
    updated_at = models.DateTimeField("mis à jour le", auto_now=True)

    class Meta:
        verbose_name = "liste de comparaison"
        verbose_name_plural = "listes de comparaison"
        constraints = [
            models.UniqueConstraint(
                fields=["session_key"], condition=models.Q(user__isnull=True), name="unique_guest_compare_session",
            ),
        ]

    def __str__(self):
        return f"Comparaison n° {self.pk} ({self.user or self.session_key})"

    def clean(self):
        if not self.user_id and not self.session_key:
            raise ValidationError("Une comparaison doit appartenir à une utilisatrice ou à une session visiteuse.")

    @property
    def product_ids(self):
        return list(self.items.values_list("product_id", flat=True))


class CompareItem(models.Model):
    compare = models.ForeignKey(Compare, on_delete=models.CASCADE, related_name="items", verbose_name="comparaison")
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="compared_by", verbose_name="produit")
    added_at = models.DateTimeField("ajouté le", auto_now_add=True)

    class Meta:
        verbose_name = "pièce comparée"
        verbose_name_plural = "pièces comparées"
        ordering = ["added_at"]  # l'ordre d'insertion est l'ordre des colonnes
        constraints = [
            models.UniqueConstraint(fields=["compare", "product"], name="unique_compare_line"),
        ]

    def clean(self):
        if self.product_id and self.product.product_type != ProductType.CLOTHING:
            raise ValidationError("Seuls les vêtements peuvent être comparés.")

    def __str__(self):
        return f"{self.product.name} dans la comparaison n° {self.compare_id}"
