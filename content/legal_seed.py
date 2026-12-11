"""
content.legal_seed — textes de départ des deux documents légaux (`terms`, `privacy`), recréés par les commandes de seed s'ils manquent.

⚠ BROUILLONS. Ces textes ne sont PAS une validation juridique : ils servent à ce que les pages existent et montrent la structure attendue
(spéc. 9.4, 9.5). Chaque document commence par une mention visible « à faire valider » : tant qu'un juriste ne les a pas relus, la mention reste
à l'écran plutôt que de laisser un texte non relu passer pour définitif. Retirez-la dans l'administration (Contenu › Documents légaux) une fois
le texte validé ; une fois modifiés là, les seeds n'y touchent plus (un brouillon encore identique à une version antérieure des seeds est en revanche mis à jour).

Champs fusionnés à l'affichage depuis l'identité de l'entreprise : {legal_name}, {trade_name}, {street}, {postal_code}, {city}, {wilaya}, {vat_number}.
"""
from datetime import date

DRAFT_NOTICE = (
    '<p><strong>Version provisoire — à faire valider par un juriste avant la mise en ligne.</strong> '
    "Cette mention disparaît quand vous modifiez le document dans l'administration.</p>"
)

_TERMS_TEMPLATE = DRAFT_NOTICE + """
<h2>Article 1 — Qui sommes-nous</h2>
<p>Le site est édité par {legal_name} (nom commercial : {trade_name}), dont le siège est situé {street}, {postal_code} {city} ({wilaya}). Numéro fiscal : {vat_number}.</p>

<h2>Article 2 — Objet</h2>
<p>Les présentes conditions générales de vente régissent toute commande passée sur le site. Passer commande implique de les avoir lues et acceptées.</p>

<h2>Article 3 — Produits et prix</h2>
<p>Les pièces sont présentées avec la plus grande exactitude possible ; de légères différences de teinte peuvent exister selon les écrans. Les prix sont indiqués en dinars algériens (DA), hors TVA ; la TVA applicable est ajoutée lors de la commande et détaillée au récapitulatif.</p>

<h2>Article 4 — Commande</h2>
<p>La commande se fait en quatre étapes : informations, livraison, paiement, vérification. Vous pouvez relire et modifier votre commande avant de la confirmer. Un e-mail de confirmation vous est envoyé, puis un e-mail à chaque changement de statut.</p>

<h2>Article 5 — Paiement</h2>
<p>Le paiement s'effectue par carte CIB ou Edahabia sur la page sécurisée d'un prestataire de paiement, par virement BaridiMob / CCP avec envoi d'un justificatif, ou selon les modalités convenues pour une commande manuelle. Une commande payée par virement n'est préparée qu'après vérification du justificatif.</p>

<h2>Article 6 — Livraison</h2>
<p>Les frais et délais dépendent de la wilaya de livraison et du mode choisi (domicile ou point relais, standard ou express) ; ils sont affichés avant la confirmation. La livraison est offerte au-delà du seuil indiqué dans le tunnel de commande.</p>

<h2>Article 7 — Essayage et retouches en magasin</h2>
<p>L'essayage et les retouches se réservent en ligne pour un créneau et un magasin donnés ; la réservation est confirmée par le magasin. Le tarif d'une retouche est celui de la formule affichée au moment de la demande.</p>

@@ART8@@<h2>Article 9 — Protection NAYRA</h2>
<p>La Protection NAYRA est un service commercial proposé par {trade_name} ; ce n'est pas un contrat d'assurance. Ses conditions sont détaillées sur la page dédiée.</p>

<h2>Article 10 — Données personnelles</h2>
<p>Le traitement de vos données est décrit dans notre politique de confidentialité.</p>

<h2>Article 11 — Droit applicable</h2>
<p>Les présentes conditions sont soumises au droit algérien. Tout litige relève des juridictions compétentes du lieu du siège de {legal_name}.</p>
"""

_PRIVACY_TEMPLATE = DRAFT_NOTICE + """
<h2>1. Responsable du traitement</h2>
<p>{legal_name} ({trade_name}), {street}, {postal_code} {city} ({wilaya}). Pour toute question relative à vos données : privacy@nayra.dz.</p>

<h2>2. Données que nous collectons</h2>
@@COLLECT@@
<h2>3. Pourquoi nous les utilisons</h2>
<p>Exécuter vos commandes et réservations, vous prévenir de leur avancement, vérifier les paiements par virement, répondre à vos messages, et, si vous l'avez accepté, vous informer de nos nouveautés.</p>

<h2>4. Justificatifs de paiement</h2>
<p>Les justificatifs que vous téléversez ne sont consultables que par les personnes chargées de les vérifier. Ils sont conservés le temps nécessaire au contrôle comptable.</p>

<h2>5. Destinataires</h2>
<p>Nos équipes habilitées, nos magasins pour vos réservations, nos transporteurs pour la livraison, et notre prestataire de paiement pour les paiements par carte. Nous ne vendons pas vos données.</p>

<h2>6. Durée de conservation</h2>
<p>Durée à préciser par le service juridique, dans le respect de la loi n° 18-07 relative à la protection des personnes physiques dans le traitement des données à caractère personnel.</p>

<h2>7. Vos droits</h2>
<p>Vous pouvez demander l'accès, la rectification ou la suppression de vos données, et vous opposer à leur utilisation à des fins commerciales, en écrivant à privacy@nayra.dz.</p>

<h2>8. Cookies</h2>
<p>Le site utilise uniquement les cookies nécessaires à son fonctionnement (session, panier, préférences).</p>
"""

# Fragments qui changent d'une version à l'autre. Le texte courant est le modèle + la version courante ; LEGACY_BODIES garde les
# versions antérieures telles que les seeds les ont écrites, pour reconnaître un brouillon jamais touché (voir
# core.management.commands._seed_utils.ensure_legal_documents).
_ART8_V1 = "<h2>Article 8 — Retours, réclamations et garantie</h2>\n<p>Les modalités de retour, d'échange et de rétractation, ainsi que le traitement des réclamations, sont à compléter par le service juridique avant la mise en ligne. Pour toute réclamation, écrivez-nous depuis la page Contact.</p>\n\n"
_ART8_V2 = "<h2>Article 8 — Retours, remboursements et réclamations</h2>\n<h3>8.1 Qui peut demander un retour, et quand</h3>\n<p>Un retour se demande en ligne, pour une commande livrée, dans le délai de retour indiqué sur votre commande et sur la page de demande. Ce délai est compté à partir de l'étape « Livrée » du suivi ; la date limite est affichée, elle n'est pas à calculer. Avec un compte, la demande se fait depuis le détail de la commande. Sans compte, elle se fait avec la référence de la commande et l'e-mail utilisé pour la passer.</p>\n\n<h3>8.2 Articles concernés</h3>\n<p>Les vêtements et accessoires peuvent être retournés en totalité ou en partie (article par article, quantité par quantité). Sont exclus : les pièces confectionnées sur mesure ou personnalisées pour vous, les produits signalés comme non retournables sur leur fiche, et les articles déjà retournés.</p>\n\n<h3>8.3 Motifs</h3>\n<p>Vous choisissez un motif parmi : la taille ne convient pas, article défectueux ou abîmé, article non conforme à la description, changement d'avis, autre motif. Pour un article défectueux ou abîmé, vous pouvez joindre une photo à votre demande.</p>\n\n<h3>8.4 Déroulement</h3>\n<ol>\n<li>Vous déposez la demande en ligne et recevez un e-mail de confirmation.</li>\n<li>Notre équipe l'examine : elle l'approuve, ou la refuse en vous indiquant le motif du refus.</li>\n<li>Si elle est approuvée, vous renvoyez l'article en suivant les consignes affichées sur la page de votre retour.</li>\n<li>À réception, l'article est contrôlé.</li>\n<li>Le remboursement est ensuite enregistré et vous en êtes informée par e-mail.</li>\n</ol>\n<p>Vous pouvez annuler votre demande tant que l'article n'est pas arrivé chez nous.</p>\n\n<h3>8.5 Frais de renvoi</h3>\n<p>Les frais de renvoi sont à votre charge, sauf lorsque le motif est imputable à {trade_name} (article défectueux, abîmé ou non conforme à la description) : le renvoi est alors à notre charge et les frais de livraison d'origine vous sont remboursés au prorata des articles retournés.</p>\n\n<h3>8.6 Remboursement</h3>\n<p>Le retour donne lieu à un remboursement ; il n'y a pas d'échange : si vous souhaitez une autre taille ou une autre pièce, passez une nouvelle commande. Le montant remboursé correspond au prix payé pour les articles retournés, remise et TVA comprises, au prorata ; il n'excède jamais ce que vous avez payé. Les frais de livraison d'origine ne sont remboursés que dans le cas décrit à l'article 8.5.</p>\n<p>Le remboursement est effectué par virement bancaire, par CCP / BaridiMob ou en espèces en magasin, et il vous est communiqué avec sa référence. Il n'est enregistré qu'après réception et contrôle de l'article.</p>\n\n<h3>8.7 Contrôle à réception</h3>\n<p>Un article reçu abîmé ou non conforme à ce que nous avons expédié peut faire l'objet d'un refus de remboursement, motivé par écrit. Seul un article reçu en bon état est remis en vente.</p>\n\n<h3>8.8 Réclamations et droits légaux</h3>\n<p>Ces modalités s'appliquent sans préjudice des droits que la loi reconnaît aux consommateurs, notamment en matière de rétractation et de garantie. Pour toute réclamation, écrivez-nous depuis la page Contact ou à legal@nayra.dz.</p>\n\n"
_COLLECT_V1 = '<p>Identité et coordonnées (nom, e-mail, téléphone, adresses), contenu de vos commandes, réservations et messages, justificatifs de paiement que vous téléversez, avis publiés, préférences de compte, et données techniques nécessaires au fonctionnement du site (session, panier).</p>\n'
_COLLECT_V2 = '<p>Identité et coordonnées (nom, e-mail, téléphone, adresses), contenu de vos commandes, réservations et messages, demandes de retour (motif, commentaire, photo éventuelle) et références de remboursement, justificatifs de paiement que vous téléversez, avis publiés, préférences de compte, et données techniques nécessaires au fonctionnement du site (session, panier).</p>\n'


def _build(template, **fragments):
    for key, value in fragments.items():
        template = template.replace(f"@@{key}@@", value)
    return template


TERMS_BODY = _build(_TERMS_TEMPLATE, ART8=_ART8_V2)
PRIVACY_BODY = _build(_PRIVACY_TEMPLATE, COLLECT=_COLLECT_V2)
LEGACY_BODIES = {
    "terms": (_build(_TERMS_TEMPLATE, ART8=_ART8_V1),),
    "privacy": (_build(_PRIVACY_TEMPLATE, COLLECT=_COLLECT_V1),),
}

LEGAL_DOCUMENTS = {
    "terms": ("Conditions générales de vente", date(2026, 12, 12), TERMS_BODY),
    "privacy": ("Politique de confidentialité", date(2026, 12, 12), PRIVACY_BODY),
}
