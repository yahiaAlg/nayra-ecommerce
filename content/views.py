"""
content.views — accueil, à propos, journal, centre d'aide, pages légales et 404 (spéc. 9, 6.20).

Texte éditable en admin, chiffres calculés : le nombre de magasins, de pièces et le vêtement vedette ne sont jamais
stockés (« les chiffres affichés doivent être vrais », 9.2). La correspondance du centre d'aide est dans
`content.utils.search_faq`, partagée par la page (`?q=`) et la recherche en direct pour qu'elles s'accordent.

Écarts corrigés par rapport au bike :
  * la recherche du centre d'aide compare au LIBELLÉ français de la catégorie, pas à son code technique ;
  * le formulaire de contact du centre d'aide est `HelpContactForm` (toujours classé « Support », P11) ;
  * la page 404 ne dépend pas de la base pour s'afficher : si la lecture du texte échoue, les valeurs par défaut servent ;
  * un témoignage est un avis approuvé à cinq étoiles (jamais un texte figé).
"""
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET

from catalog.models import Category, Product, ProductType, Review
from core.models import CompanyInfo
from stores.models import Store
from support.forms import HelpContactForm
from support.views import save_contact_message, toast_form_errors

from .forms import FAQSearchForm
from .models import (
    AboutPageContent,
    HomePageContent,
    LegalDocument,
    NotFoundPageContent,
    Story,
    SupportPageContent,
)
from .utils import faq_category_tiles, group_faq, merge_company_fields, merge_store_count, search_faq

FEATURED_PIECE_COUNT = 4  # spéc. 9.1 : « four featured pieces »
TESTIMONIAL_COUNT = 3
CAROUSEL_FALLBACK_COUNT = 6
LEGAL_TERMS, LEGAL_PRIVACY = "terms", "privacy"


def _active_clothing():
    return Product.objects.filter(product_type=ProductType.CLOTHING, is_active=True)


def _flagship():
    """Le vêtement actif le plus cher : le « vêtement vedette » de l'accueil et du bandeau de l'à-propos."""
    return _active_clothing().order_by("-price", "-pk").first()


def _category_tiles():
    """Tuiles en arche : chaque catégorie active de vêtements avec la photo d'une de ses pièces ACTIVES
    (jamais celle d'une pièce retirée). Une catégorie sans pièce en ligne n'a pas de tuile."""
    tiles = []
    for category in Category.objects.filter(product_type=ProductType.CLOTHING, is_active=True):
        product = _active_clothing().filter(category=category).order_by("-created_at").first()
        if product is not None:
            tiles.append({"category": category, "image": product.images.first()})
    return tiles


def home_view(request):
    """9.1 : texte éditable, mais pièces, catégories, vedette, nombre de magasins et témoignages sont calculés."""
    home = HomePageContent.get_solo()
    flagship = _flagship()
    store_count = Store.objects.filter(is_active=True).count()

    # Carrousel : les lignes saisies en admin, à défaut la galerie du vêtement vedette (une installation neuve n'est pas vide).
    carousel_slides = list(home.carousel_slides.all())
    if not carousel_slides and flagship is not None:
        carousel_slides = [
            {"image": image.image, "caption": flagship.name}
            for image in flagship.images.all()[:CAROUSEL_FALLBACK_COUNT]
        ]

    return render(request, "content/home.html", {
        "home": home,
        "fitting_body": merge_store_count(home.fitting_body, store_count),
        "store_count": store_count,
        "featured_pieces": _active_clothing().order_by("-rating_cached", "-created_at", "-pk")[:FEATURED_PIECE_COUNT],
        "categories": Category.objects.filter(product_type=ProductType.CLOTHING, is_active=True),
        "category_tiles": _category_tiles(),  # sous-ensemble de `categories` : celles qui ont une pièce en ligne, avec sa photo
        "flagship": flagship,
        "flagship_specs": flagship.specs.all() if flagship is not None else [],
        "flagship_image": flagship.images.first() if flagship is not None else None,  # repli de chaque emplacement d'image
        "carousel_slides": carousel_slides,
        "showcase_panels": home.showcase_panels.all(),
        "testimonials": Review.objects.filter(is_approved=True, rating=5).select_related("product")[:TESTIMONIAL_COUNT],
    })


def about_view(request):
    """9.2 : nombre de pièces et de magasins calculés ; les deux autres chiffres sont du texte éditable."""
    hero_piece = _flagship()
    return render(request, "content/about.html", {
        "about": AboutPageContent.get_solo(),
        "piece_count": _active_clothing().count(),
        "store_count": Store.objects.filter(is_active=True).count(),
        "hero_piece": hero_piece,
        "hero_image": hero_piece.images.first() if hero_piece is not None else None,
    })


def story_list_view(request):
    """9.3 : l'article le plus récent en vedette, les autres en grille (il n'apparaît pas deux fois)."""
    published = list(Story.objects.filter(is_published=True))
    return render(request, "content/story_list.html", {
        "featured_story": published[0] if published else None,
        "stories": published[1:],
    })


def story_detail_view(request, slug):
    """Le corps est du texte brut : le gabarit le rend avec retours à la ligne, jamais comme HTML."""
    story = get_object_or_404(Story, slug=slug, is_published=True)
    return render(request, "content/story_detail.html", {"story": story})


def support_view(request):
    """
    6.20 : quatre catégories avec compte et icône, recherche en direct qui s'accorde avec `?q=`, formulaire de contact
    embarqué (nom, e-mail, objet, message ; classé « Support »). Un envoi réussi redirige avec un toast (PRG).
    """
    if request.method == "POST":
        contact_form = HelpContactForm(request.POST, user=request.user)
        if contact_form.is_valid():
            save_contact_message(request, contact_form)
            return redirect("content:support")
        toast_form_errors(request, contact_form)
    else:
        contact_form = HelpContactForm(user=request.user)

    search_form = FAQSearchForm(request.GET)
    query = search_form.query()
    entries = list(search_faq(query))
    return render(request, "content/support.html", {
        "search_form": search_form,
        "contact_form": contact_form,
        "query": query,
        "entries": entries,
        "faq_groups": group_faq(entries),
        "result_count": len(entries),
        "categories": faq_category_tiles(),
        "support": SupportPageContent.get_solo(),
    })


@require_GET
def faq_search_json(request):
    """Recherche en direct : les mêmes sections que `support_view` pour le même `q` (une seule fonction de correspondance)."""
    query = FAQSearchForm(request.GET).query()
    entries = list(search_faq(query))
    return JsonResponse({"query": query, "count": len(entries), "categories": group_faq(entries)})


def _legal_document_view(request, template_name, slug):
    company = CompanyInfo.get_solo()
    document = get_object_or_404(LegalDocument, slug=slug)
    return render(request, template_name, {
        "document": document,
        "document_body": merge_company_fields(document.body, company),  # identité fusionnée : jamais périmée
    })


def terms_view(request):
    return _legal_document_view(request, "content/terms.html", LEGAL_TERMS)


def privacy_view(request):
    return _legal_document_view(request, "content/privacy.html", LEGAL_PRIVACY)


def page_not_found_view(request, exception=None):
    """`handler404`. Un 404 ne doit jamais devenir un 500 : sans accès à la base, on affiche le texte par défaut."""
    try:
        not_found = NotFoundPageContent.get_solo()
    except Exception:
        not_found = NotFoundPageContent()
    return render(request, "content/404.html", {"not_found": not_found}, status=404)


def permission_denied_view(request, exception=None):
    """
    `handler403` (extension retours, 2e). Texte fixe : il ne dit jamais si une référence existe ni à qui elle appartient (les pages de commande
    et de retour répondent 403 pour une étrangère comme pour une référence inconnue). Il oriente vers « Retrouver ma commande », ce qui règle le cas
    d'une invitée qui ouvre un lien d'e-mail depuis un autre appareil. S'applique aussi aux 403 de l'administration.
    """
    return render(request, "content/403.html", status=403)
