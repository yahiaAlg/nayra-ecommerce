"""
content.admin — textes éditables : accueil, à propos, aide (FAQ), contact, 404, journal et documents légaux (spéc. 9).

Les pages d'accueil, à propos, contact et 404 sont des singletons ; leurs lignes répétées (chiffres, défilement,
diapositives, panneaux, valeurs, chronologie, équipe) s'ajoutent, se retirent et se réordonnent sans déploiement.
"""
from django import forms
from django.contrib import admin

from core.admin import SingletonAdminMixin

from .models import (
    AboutPageContent, FAQEntry, HomeCarouselSlide, HomeHeroStat, HomeMarqueeItem, HomePageContent, HomeShowcasePanel,
    LegalDocument, NotFoundPageContent, Story, SupportPageContent, TeamMember, TimelineEvent, ValueProp,
)


@admin.register(FAQEntry)
class FAQEntryAdmin(admin.ModelAdmin):
    list_display = ("question", "category", "sort_order", "is_active")
    list_filter = ("category", "is_active")
    list_editable = ("sort_order", "is_active")
    search_fields = ("question", "answer")
    ordering = ("category", "sort_order")


@admin.register(Story)
class StoryAdmin(admin.ModelAdmin):
    """Le corps est du texte brut : il est affiché avec ses retours à la ligne, jamais interprété comme du HTML."""

    list_display = ("title", "is_published", "published_at", "created_at")
    list_filter = ("is_published",)
    list_editable = ("is_published",)
    search_fields = ("title", "excerpt", "body")
    prepopulated_fields = {"slug": ("title",)}
    date_hierarchy = "published_at"
    readonly_fields = ("created_at",)


class HomeHeroStatInline(admin.TabularInline):
    model = HomeHeroStat
    extra = 1


class HomeMarqueeItemInline(admin.TabularInline):
    model = HomeMarqueeItem
    extra = 1


class HomeCarouselSlideInline(admin.TabularInline):
    model = HomeCarouselSlide
    extra = 1


class HomeShowcasePanelInline(admin.TabularInline):
    model = HomeShowcasePanel
    extra = 1


@admin.register(HomePageContent)
class HomePageContentAdmin(SingletonAdminMixin, admin.ModelAdmin):
    fieldsets = (
        ("Bandeau d'accueil", {"fields": ("hero_eyebrow", "hero_title_line1", "hero_title_line2", "hero_subtitle", "hero_image")}),
        ("Comparateur (appel à l'action)", {"fields": ("compare_eyebrow", "compare_title", "compare_body")}),
        ("Essayage en magasin", {
            "fields": ("fitting_eyebrow", "fitting_title", "fitting_body"),
            "description": "Le texte peut contenir {store_count} : il est remplacé par le vrai nombre de magasins actifs.",
        }),
        ("Savoir-faire", {"fields": ("craft_eyebrow", "craft_title_line1", "craft_title_line2", "craft_body", "craft_image")}),
        ("Bandeau cinéma", {"fields": ("cine_title_line1", "cine_title_line2", "cine_image", "cine_video")}),
        ("Appel à l'action final", {"fields": ("final_cta_title_line1", "final_cta_title_line2", "final_cta_body", "final_cta_image")}),
    )
    inlines = (HomeHeroStatInline, HomeMarqueeItemInline, HomeCarouselSlideInline, HomeShowcasePanelInline)


class ValuePropInline(admin.TabularInline):
    model = ValueProp
    extra = 1


class TimelineEventInline(admin.TabularInline):
    model = TimelineEvent
    extra = 1


class TeamMemberInline(admin.TabularInline):
    model = TeamMember
    extra = 1


@admin.register(AboutPageContent)
class AboutPageContentAdmin(SingletonAdminMixin, admin.ModelAdmin):
    fieldsets = (
        ("Bandeau", {"fields": ("hero_eyebrow", "hero_title_line1", "hero_title_line2", "hero_subtitle", "hero_image")}),
        ("Mission", {"fields": ("mission_eyebrow", "mission_title", "mission_paragraph_1", "mission_paragraph_2", "mission_paragraph_3", "mission_image")}),
        ("En chiffres", {
            "fields": ("stats_eyebrow", "stats_title", "clients_stat_value", "clients_stat_label", "quality_stat_value", "quality_stat_label"),
            "description": "Le nombre de pièces et de magasins est calculé, jamais saisi ; ces deux chiffres-ci sont du texte éditable.",
        }),
        ("Nos valeurs", {"fields": ("values_eyebrow", "values_title")}),
        ("Notre histoire", {"fields": ("timeline_eyebrow", "timeline_title")}),
        ("Équipe", {"fields": ("team_eyebrow", "team_title")}),
        ("Appel à l'action", {"fields": ("cta_eyebrow", "cta_title", "cta_body")}),
    )
    inlines = (ValuePropInline, TimelineEventInline, TeamMemberInline)


@admin.register(SupportPageContent)
class SupportPageContentAdmin(SingletonAdminMixin, admin.ModelAdmin):
    fieldsets = (
        ("E-mail", {"fields": ("email_support", "email_sales", "email_response_note")}),
        ("Horaires", {"fields": ("hours_text",)}),
    )


@admin.register(NotFoundPageContent)
class NotFoundPageContentAdmin(SingletonAdminMixin, admin.ModelAdmin):
    fieldsets = (("Page 404", {"fields": ("heading", "body")}),)


class LegalDocumentForm(forms.ModelForm):
    """Les pages `terms` et `privacy` cherchent leur document par ce slug : un slug libre ferait une page 404."""

    slug = forms.ChoiceField(
        label="Document", choices=[("terms", "Conditions générales de vente"), ("privacy", "Politique de confidentialité")],
    )

    class Meta:
        model = LegalDocument
        fields = "__all__"


@admin.register(LegalDocument)
class LegalDocumentAdmin(admin.ModelAdmin):
    """Le texte peut contenir {legal_name}, {city}… : l'identité de l'entreprise est fusionnée à l'affichage, jamais périmée."""

    form = LegalDocumentForm
    list_display = ("title", "slug", "last_updated")
    search_fields = ("title", "body")

    def get_readonly_fields(self, request, obj=None):
        return ("slug",) if obj else ()

    def get_form(self, request, obj=None, **kwargs):
        if obj:  # le slug n'est plus modifiable : il est lu seulement
            kwargs["exclude"] = ("slug",)
        return super().get_form(request, obj, **kwargs)
