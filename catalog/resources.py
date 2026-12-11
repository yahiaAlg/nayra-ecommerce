"""
catalog.resources — import / export en masse (django-import-export) des catégories et des produits.

`slug` est la clé métier de chacun (unique, ré-importer retrouve la ligne) ; la catégorie d'un produit se résout par son
slug, une feuille de calcul ne connaissant pas les identifiants internes : importez les catégories d'abord.

`clean_model_instances = True` : sans lui, l'import saute `full_clean()` et pourrait violer `Product.clean()` (film produit
sur un accessoire, slug réécrit d'un produit déjà commandé — BR-CAT-01). Exclus volontairement : les caches de note
(dérivés), les dates (gérées par Django) et les lignes liées (couleurs, tailles, images, options…), gérées par les inlines.
Les en-têtes de colonnes restent les noms de champs : c'est le contrat du fichier, pas du texte affiché.
"""
from import_export import fields, resources
from import_export.widgets import ForeignKeyWidget

from .models import Category, Product


class CategoryResource(resources.ModelResource):
    class Meta:
        model = Category
        import_id_fields = ("slug",)
        fields = export_order = ("slug", "name", "product_type", "is_active")
        skip_unchanged = True
        report_skipped = True
        clean_model_instances = True


class ProductResource(resources.ModelResource):
    category = fields.Field(column_name="category", attribute="category", widget=ForeignKeyWidget(Category, field="slug"))

    class Meta:
        model = Product
        import_id_fields = ("slug",)
        fields = export_order = (
            "slug", "name", "product_type", "category", "price", "old_price", "description",
            "stock_quantity", "low_stock_threshold", "is_pre_order", "badge", "video_trailer_url", "is_active",
        )
        skip_unchanged = True
        report_skipped = True
        clean_model_instances = True
