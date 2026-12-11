"""
catalog.admin — produits, catégories, personnalisations, médias, avis, et la lecture des favoris / comparateurs.

L'activation d'un produit est conditionnée par BR-CAT-06 via `catalog.utils.get_publish_blockers`, contrôlée APRÈS
l'enregistrement des inlines (images comprises) ; un produit qui n'a pas encore mérité d'être actif reste inactif, avec
un avertissement, au lieu de bloquer la sauvegarde. Les inlines suivent le type : les groupes de personnalisation et les
accessoires recommandés n'existent que pour un vêtement (BR-CAT-05).

Les options d'un groupe de personnalisation se gèrent depuis la fiche du groupe : Django n'a pas d'inlines imbriqués.
Enregistrer ou masquer un avis rafraîchit la note en cache du produit (signal), donc fiches, tris et comparateur s'accordent.
"""
from django.contrib import admin, messages
from import_export.admin import ImportExportModelAdmin

from .models import (
    AvailabilityStatus, Category, Compare, CompareItem, FavoriteItem, Favorites, Option, OptionGroup, Product, ProductColor,
    ProductImage, ProductSize, ProductSpec, ProductType, RecommendedAccessory, RelatedProduct, Review,
)
from .resources import CategoryResource, ProductResource
from .utils import get_publish_blockers


@admin.register(Category)
class CategoryAdmin(ImportExportModelAdmin):
    resource_class = CategoryResource
    list_display = ("name", "product_type", "is_active")
    list_filter = ("product_type", "is_active")
    list_editable = ("is_active",)
    search_fields = ("name",)
    prepopulated_fields = {"slug": ("name",)}


class ProductColorInline(admin.TabularInline):
    model = ProductColor
    extra = 1


class ProductSizeInline(admin.TabularInline):
    model = ProductSize
    extra = 1


class ProductImageInline(admin.TabularInline):
    model = ProductImage
    extra = 1
    fields = ("image", "alt_text", "sort_order")


class ProductSpecInline(admin.TabularInline):
    model = ProductSpec
    extra = 1


class OptionGroupInline(admin.TabularInline):
    model = OptionGroup
    extra = 1
    fields = ("name", "sort_order")
    show_change_link = True  # les options se gèrent depuis la fiche du groupe


class RelatedProductInline(admin.TabularInline):
    model = RelatedProduct
    fk_name = "product"
    extra = 1
    autocomplete_fields = ("related_product",)


class RecommendedAccessoryInline(admin.TabularInline):
    model = RecommendedAccessory
    fk_name = "clothing"
    extra = 1
    autocomplete_fields = ("accessory",)


@admin.register(Product)
class ProductAdmin(ImportExportModelAdmin):
    resource_class = ProductResource
    list_display = ("name", "product_type", "category", "price", "stock_quantity", "availability_label", "badge", "is_active")
    list_filter = ("product_type", "category", "badge", "is_active", "is_pre_order")
    list_editable = ("price", "stock_quantity", "is_active")
    search_fields = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}
    autocomplete_fields = ("category",)
    readonly_fields = ("rating_cached", "review_count_cached", "created_at", "updated_at")
    common_inlines = [ProductColorInline, ProductSizeInline, ProductImageInline, ProductSpecInline, RelatedProductInline]

    @admin.display(description="Disponibilité")
    def availability_label(self, obj):
        return AvailabilityStatus(obj.availability_status).label

    def get_inline_instances(self, request, obj=None):
        """BR-CAT-05 : personnalisations et accessoires recommandés = vêtements seulement (les deux s'affichent à l'ajout, le type n'étant pas choisi)."""
        classes = list(self.common_inlines)
        if obj is None or obj.product_type == ProductType.CLOTHING:
            classes += [OptionGroupInline, RecommendedAccessoryInline]
        return [cls(self.model, self.admin_site) for cls in classes]

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        product = form.instance
        if product.is_active:
            blockers = get_publish_blockers(product)
            if blockers:
                Product.objects.filter(pk=product.pk).update(is_active=False)
                self.message_user(request, "Resté inactif — pour publier : " + " ".join(blockers), level=messages.WARNING)


class OptionInline(admin.TabularInline):
    model = Option
    extra = 1


@admin.register(OptionGroup)
class OptionGroupAdmin(admin.ModelAdmin):
    list_display = ("name", "product", "sort_order", "has_default_option")
    list_filter = ("product__product_type",)
    search_fields = ("name", "product__name")
    autocomplete_fields = ("product",)
    inlines = [OptionInline]

    @admin.display(boolean=True, description="Option par défaut")
    def has_default_option(self, obj):
        return obj.has_default_option()


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ("product", "author_name", "rating", "is_approved", "is_verified_purchase", "created_at")
    list_filter = ("is_approved", "is_verified_purchase", "rating")
    list_editable = ("is_approved",)
    search_fields = ("author_name", "title", "body", "product__name")
    autocomplete_fields = ("product", "user")
    readonly_fields = ("is_verified_purchase", "created_at", "updated_at")  # « Achat vérifié » est posé par le serveur, jamais saisi


class ReadOnlyCollectionAdmin(admin.ModelAdmin):
    """Favoris et comparateurs : des collections vivantes, lues pour comprendre ce qu'une cliente a gardé, jamais écrites ici."""

    list_display = ("id", "user", "session_key", "line_count", "updated_at")
    search_fields = ("user__username", "user__email", "session_key")
    readonly_fields = ("user", "session_key", "created_at", "updated_at")

    @admin.display(description="Articles")
    def line_count(self, obj):
        return obj.items.count()

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


class FavoriteItemInline(admin.TabularInline):
    model = FavoriteItem
    extra = 0
    can_delete = False
    fields = readonly_fields = ("product", "added_at")

    def has_add_permission(self, request, obj=None):
        return False


class CompareItemInline(FavoriteItemInline):
    model = CompareItem


@admin.register(Favorites)
class FavoritesAdmin(ReadOnlyCollectionAdmin):
    inlines = [FavoriteItemInline]


@admin.register(Compare)
class CompareAdmin(ReadOnlyCollectionAdmin):
    inlines = [CompareItemInline]
