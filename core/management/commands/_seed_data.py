"""
Données de démonstration de `seed_full` (aucune n'est semée par `seed_minimal`). Tout est fictif et en français : noms de pièces, magasins
(adresses plausibles, téléphones factices), clientes (adresses `@example.com`, jamais une vraie boîte), tarifs et promesses de service.
Les prix, délais et garanties de ce fichier sont des exemples : la direction fixe les vrais dans l'administration.
"""
from decimal import Decimal as D

SHIPPING_ZONES = [  # (wilaya, domicile, point relais, jours min, jours max)
    ("16", D("500"), D("300"), 1, 2),    # Alger
    ("19", D("600"), D("350"), 2, 3),    # Sétif
    ("31", D("650"), D("400"), 2, 3),    # Oran
    ("25", D("700"), D("400"), 2, 4),    # Constantine
    ("30", D("1000"), D("600"), 4, 6),   # Ouargla
    ("11", D("1400"), D("900"), 5, 8),   # Tamanrasset
]

INSTALLMENT_PLANS = [  # (mois, mise en avant, apport nul possible, description) — taux 0 % : à confirmer avec le juriste (spéc. 9.5)
    (3, False, True, "Trois mensualités égales, sans intérêt."),
    (6, True, False, "Six mensualités égales, sans intérêt."),
    (12, False, False, "Douze mensualités égales, sans intérêt."),
]

PROTECTION_TIERS = [  # (formule, prix, franchise, mise en avant, points forts)
    ("essential", D("1500"), None, False, ["Retouche d'ourlet offerte", "Nettoyage professionnel annuel"]),
    ("comfort", D("3000"), D("1000"), True, ["Tout l'essentiel", "Retouches d'ajustement incluses", "Réparation des accidents de couture"]),
    ("prestige", D("5000"), D("0"), False, ["Tout le confort", "Entretien saisonnier", "Remplacement de la pièce en cas de dommage accidentel"]),
]

ALTERATION_TIERS = [
    ("hem", D("800"), "Raccourcir ou allonger un ourlet, pour une longueur parfaite."),
    ("fit", D("1500"), "Reprendre la pièce à votre taille : épaules, taille, manches."),
    ("full", D("3500"), "Une retouche complète sur mesure, avec essayages."),
]

STORES = [  # (nom, ville, wilaya, adresse, téléphone, e-mail, latitude, longitude, horaires)
    ("NAYRA Alger Centre", "Alger", "16", "12 rue Didouche Mourad, Alger Centre", "021 00 10 01", "alger@example.com", D("36.7650"), D("3.0530"), "Dim–Jeu 10h–19h, Sam 10h–17h"),
    ("NAYRA Sétif", "Sétif", "19", "8 avenue du 8 Mai 1945, Sétif", "036 00 10 02", "setif@example.com", D("36.1900"), D("5.4100"), "Dim–Jeu 10h–19h, Sam 10h–17h"),
    ("NAYRA Oran", "Oran", "31", "25 boulevard Mascara, Oran", "041 00 10 03", "oran@example.com", D("35.6970"), D("-0.6300"), "Dim–Jeu 10h–19h, Sam 10h–17h"),
    ("NAYRA Constantine", "Constantine", "25", "3 rue Larbi Ben M'Hidi, Constantine", "031 00 10 04", "constantine@example.com", D("36.3650"), D("6.6150"), "Dim–Jeu 10h–18h"),
]

CATEGORIES = [  # (nom, type)
    ("Robes", "clothing"), ("Manteaux et vestes", "clothing"), ("Tailleurs", "clothing"), ("Jupes et pantalons", "clothing"),
    ("Tenues de soirée", "clothing"),
    ("Foulards", "accessory"), ("Sacs", "accessory"), ("Ceintures", "accessory"), ("Bijoux", "accessory"),
]

SIZES_CLOTHING = ["XS", "S", "M", "L", "XL"]
SIZES_BELT = ["S", "M", "L"]

# Chaque pièce : slug, nom, type, catégorie, prix, ancien prix, badge, stock, seuil bas, précommande, active, description, points forts,
# couleurs, tailles, caractéristiques, personnalisations [(groupe, [(option, supplément, par défaut)])].
LINING = ("Doublure", [("Standard", D("0"), True), ("Soie naturelle", D("1200"), False)])
LENGTH = ("Longueur", [("Longueur d'origine", D("0"), True), ("Raccourcie sur mesure", D("800"), False)])
COLORS = {
    "bordeaux": ("Bordeaux", "#5B1A2E"), "ivoire": ("Ivoire", "#F2E8DC"), "noir": ("Noir", "#1A1216"), "rose": ("Rose poudré", "#E8B4BC"),
    "emeraude": ("Émeraude", "#1F5C4A"), "camel": ("Camel", "#B98A5E"), "bleu": ("Bleu nuit", "#1E2A4A"), "sable": ("Sable", "#D8C3A5"),
}

PRODUCTS = [
    dict(slug="robe-yasmine", name="Robe Yasmine", type="clothing", category="Robes", price=D("7900"), old=None, badge="best_seller", stock=24, low=5,
         description="Une robe fluide à taille marquée, coupée pour tomber juste et bouger avec vous.",
         features=["Coupe fluide et taille marquée", "Fermeture invisible dans le dos", "Doublure légère"],
         colors=["bordeaux", "ivoire", "noir"], sizes=SIZES_CLOTHING, specs=[("Matière", "Crêpe"), ("Longueur (cm)", "120"), ("Entretien", "Nettoyage à sec")],
         options=[LINING, LENGTH]),
    dict(slug="robe-lina-soie", name="Robe Lina en soie", type="clothing", category="Robes", price=D("12900"), old=D("14500"), badge="sale", stock=12, low=5,
         description="La soie, simplement : un drapé léger, une encolure douce, une robe de toutes les occasions.",
         features=["Soie au toucher fluide", "Encolure bateau", "Manches trois-quarts"],
         colors=["rose", "emeraude"], sizes=SIZES_CLOTHING, specs=[("Matière", "Soie"), ("Longueur (cm)", "115"), ("Entretien", "Nettoyage à sec")],
         options=[LINING]),
    dict(slug="robe-ines-longue", name="Robe longue Inès", type="clothing", category="Robes", price=D("9800"), old=None, badge="new", stock=18, low=5,
         description="Une silhouette longue et aérienne, pensée pour les belles journées.",
         features=["Longueur cheville", "Taille élastiquée confortable", "Poches discrètes"],
         colors=["sable", "bleu"], sizes=SIZES_CLOTHING, specs=[("Matière", "Viscose"), ("Longueur (cm)", "135"), ("Entretien", "Lavage délicat")],
         options=[LENGTH]),
    dict(slug="caftan-soraya", name="Caftan Soraya", type="clothing", category="Robes", price=D("15500"), old=None, badge="limited", stock=2, low=5,
         description="Un caftan brodé à la main, en quantité limitée.",
         features=["Broderies à la main", "Coupe ample", "Série limitée"],
         colors=["bordeaux", "ivoire"], sizes=["S", "M", "L"], specs=[("Matière", "Velours"), ("Longueur (cm)", "140"), ("Entretien", "Nettoyage à sec")],
         options=[LINING]),
    dict(slug="manteau-amira", name="Manteau Amira en laine", type="clothing", category="Manteaux et vestes", price=D("18900"), old=None, badge="best_seller", stock=15, low=5,
         description="Un manteau long en laine, structuré sans être lourd.",
         features=["Laine mélangée", "Col châle", "Ceinture amovible"],
         colors=["camel", "noir"], sizes=SIZES_CLOTHING, specs=[("Matière", "Laine mélangée"), ("Longueur (cm)", "105"), ("Entretien", "Nettoyage à sec")],
         options=[LINING]),
    dict(slug="veste-samia", name="Veste Samia", type="clothing", category="Manteaux et vestes", price=D("8700"), old=None, badge="", stock=20, low=5,
         description="Une veste courte à l'épaule nette, qui habille un jean comme une robe.",
         features=["Épaules structurées", "Deux poches plaquées", "Boutons nacrés"],
         colors=["noir", "ivoire"], sizes=SIZES_CLOTHING, specs=[("Matière", "Coton mélangé"), ("Longueur (cm)", "58"), ("Entretien", "Lavage délicat")],
         options=[]),
    dict(slug="tailleur-nour", name="Tailleur Nour", type="clothing", category="Tailleurs", price=D("16900"), old=D("18500"), badge="sale", stock=10, low=5,
         description="Veste et pantalon assortis, pour un tailleur net qui se porte aussi séparément.",
         features=["Veste croisée", "Pantalon droit taille haute", "Se porte en ensemble ou séparément"],
         colors=["bleu", "noir"], sizes=SIZES_CLOTHING, specs=[("Matière", "Laine froide"), ("Longueur pantalon (cm)", "102"), ("Entretien", "Nettoyage à sec")],
         options=[LINING, LENGTH]),
    dict(slug="ensemble-rym", name="Ensemble Rym", type="clothing", category="Tailleurs", price=D("11900"), old=None, badge="new", stock=14, low=5,
         description="Un ensemble deux pièces, léger et facile à vivre.",
         features=["Haut ajusté", "Pantalon large", "Matière respirante"],
         colors=["sable", "emeraude"], sizes=SIZES_CLOTHING, specs=[("Matière", "Lin mélangé"), ("Entretien", "Lavage délicat")],
         options=[]),
    dict(slug="jupe-plissee-maissa", name="Jupe plissée Maïssa", type="clothing", category="Jupes et pantalons", price=D("5900"), old=None, badge="", stock=30, low=5,
         description="Une jupe plissée qui danse à chaque pas.",
         features=["Plissé permanent", "Taille élastiquée", "Mi-longue"],
         colors=["rose", "camel", "noir"], sizes=SIZES_CLOTHING, specs=[("Matière", "Polyester recyclé"), ("Longueur (cm)", "78"), ("Entretien", "Lavage en machine à 30 °C")],
         options=[LENGTH]),
    dict(slug="pantalon-hana", name="Pantalon Hana", type="clothing", category="Jupes et pantalons", price=D("6900"), old=None, badge="best_seller", stock=0, low=5,
         description="Le pantalon large qu'on remet toujours. Épuisé en ce moment.",
         features=["Coupe large", "Taille haute", "Deux poches"],
         colors=["noir", "bleu"], sizes=SIZES_CLOTHING, specs=[("Matière", "Crêpe"), ("Longueur (cm)", "104"), ("Entretien", "Lavage délicat")],
         options=[]),
    dict(slug="robe-leila-soiree", name="Robe de soirée Leïla", type="clothing", category="Tenues de soirée", price=D("22500"), old=None, badge="new", stock=0, low=5,
         description="Une robe de soirée à paillettes discrètes. Disponible en précommande.",
         features=["Dos nu soigné", "Fente latérale", "Précommande : expédiée dès réception"],
         colors=["bordeaux", "noir"], sizes=["S", "M", "L"], specs=[("Matière", "Satin"), ("Longueur (cm)", "150"), ("Entretien", "Nettoyage à sec")],
         options=[LINING], pre_order=True),
    dict(slug="robe-archive-zora", name="Robe Zora (archive)", type="clothing", category="Robes", price=D("6500"), old=None, badge="", stock=5, low=5,
         description="Pièce retirée de la collection : n'apparaît plus sur le site.",
         features=["Retirée de la vente"], colors=["noir"], sizes=["M"], specs=[("Matière", "Coton")], options=[], active=False),

    dict(slug="foulard-safia-soie", name="Foulard Safia en soie", type="accessory", category="Foulards", price=D("3500"), old=None, badge="best_seller", stock=40, low=5,
         description="Un carré de soie imprimé, à nouer dans les cheveux, au cou ou sur un sac.",
         features=["Soie", "Roulotté main", "90 × 90 cm"], colors=["rose", "bordeaux"], sizes=[], specs=[("Matière", "Soie"), ("Dimensions", "90 × 90 cm")], options=[]),
    dict(slug="foulard-ikram", name="Foulard Ikram", type="accessory", category="Foulards", price=D("2200"), old=None, badge="", stock=35, low=5,
         description="Un foulard léger aux motifs géométriques.",
         features=["Viscose légère", "Motifs géométriques"], colors=["sable", "emeraude"], sizes=[], specs=[("Matière", "Viscose")], options=[]),
    dict(slug="sac-nadia-cuir", name="Sac Nadia en cuir", type="accessory", category="Sacs", price=D("14500"), old=D("16000"), badge="sale", stock=9, low=5,
         description="Un sac structuré en cuir, assez grand pour le quotidien.",
         features=["Cuir véritable", "Fermeture aimantée", "Poche intérieure zippée"], colors=["camel", "noir"], sizes=[],
         specs=[("Matière", "Cuir"), ("Dimensions", "28 × 22 × 10 cm")], options=[]),
    dict(slug="pochette-lilia", name="Pochette Lilia", type="accessory", category="Sacs", price=D("6900"), old=None, badge="new", stock=3, low=5,
         description="Une pochette du soir, juste ce qu'il faut.",
         features=["Chaîne amovible", "Fermeture clipsée"], colors=["bordeaux", "ivoire"], sizes=[], specs=[("Matière", "Satin"), ("Dimensions", "22 × 12 cm")], options=[]),
    dict(slug="ceinture-dounia", name="Ceinture Dounia", type="accessory", category="Ceintures", price=D("2900"), old=None, badge="", stock=25, low=5,
         description="Une ceinture fine pour marquer la taille d'un manteau ou d'une robe.",
         features=["Boucle dorée", "Cuir souple"], colors=["camel", "noir"], sizes=SIZES_BELT, specs=[("Matière", "Cuir")], options=[]),
    dict(slug="broche-zahra", name="Broche Zahra", type="accessory", category="Bijoux", price=D("1800"), old=None, badge="limited", stock=15, low=5,
         description="Une broche sertie, pour un revers de veste ou un foulard.",
         features=["Métal doré", "Fermoir sécurisé"], colors=[], sizes=[], specs=[("Matière", "Métal doré")], options=[], returnable=False),
]

# Pièces recommandées avec un vêtement (vêtement -> accessoires) et pièces liées (produit -> produits).
RECOMMENDED = {
    "robe-yasmine": ["foulard-safia-soie", "ceinture-dounia", "pochette-lilia"],
    "robe-lina-soie": ["foulard-safia-soie", "broche-zahra"],
    "manteau-amira": ["ceinture-dounia", "sac-nadia-cuir"],
    "tailleur-nour": ["sac-nadia-cuir", "broche-zahra"],
    "robe-leila-soiree": ["pochette-lilia"],
}
RELATED = {
    "robe-yasmine": ["robe-lina-soie", "robe-ines-longue"],
    "robe-lina-soie": ["robe-yasmine", "caftan-soraya"],
    "manteau-amira": ["veste-samia", "tailleur-nour"],
    "tailleur-nour": ["ensemble-rym", "veste-samia"],
}

FAQ = [  # (catégorie, question, réponse)
    ("orders_delivery", "Quels sont les délais de livraison ?", "Entre un et huit jours ouvrés selon la wilaya et le mode choisi ; le délai exact s'affiche avant la confirmation de votre commande."),
    ("orders_delivery", "Comment suivre ma commande ?", "Depuis votre compte, ou avec votre référence et votre e-mail si vous avez commandé sans compte. Un e-mail vous prévient aussi à chaque étape."),
    ("orders_delivery", "Quels moyens de paiement acceptez-vous ?", "La carte CIB ou Edahabia, le virement BaridiMob / CCP avec envoi du justificatif, ou une commande manuelle convenue avec l'équipe."),
    ("orders_delivery", "La livraison est-elle gratuite ?", "Oui, au-delà du seuil de commande indiqué dans le tunnel de commande."),
    ("sizes_care", "Comment choisir ma taille ?", "Chaque fiche pièce indique les tailles proposées ; en cas de doute, réservez un essayage gratuit en magasin."),
    ("sizes_care", "Comment entretenir mes pièces ?", "Les consignes figurent dans les caractéristiques de chaque pièce (« Entretien »). Pour les matières délicates, privilégiez le nettoyage à sec."),
    ("alterations_service", "Combien coûte une retouche ?", "Trois formules : ourlet, ajustement et retouche complète. Le prix de chacune s'affiche sur la page de réservation."),
    ("alterations_service", "Puis-je retoucher une pièce déjà achetée ?", "Oui : depuis votre garde-robe, un lien réserve la retouche en pré-sélectionnant la pièce."),
    ("fittings_purchasing", "L'essayage est-il gratuit ?", "Oui, sur rendez-vous, dans le magasin et au créneau de votre choix."),
    ("fittings_purchasing", "Puis-je annuler un rendez-vous ?", "Écrivez-nous depuis la page Contact en indiquant la date et le magasin : nous l'annulerons avec vous."),
    ("fittings_purchasing", "Où sont vos magasins ?", "La page Magasins liste chaque adresse, ses horaires et propose l'itinéraire."),
    # Politique de retour (extension, tranche 23 / 2e). Texte brut : la page affiche la réponse en un seul paragraphe, sans champs de fusion.
    # Aucune durée écrite en dur : le délai se lit sur la commande (réglage « délai de retour »).
    ("orders_delivery", "Comment demander un retour ?", "Une fois la commande livrée, ouvrez-la depuis votre compte et choisissez « Demander un retour » : sélectionnez les articles, le motif, puis envoyez la demande. Sans compte, retrouvez votre commande avec sa référence et votre e-mail."),
    ("orders_delivery", "De combien de temps dispose-t-on pour retourner une commande ?", "Le délai est compté à partir de l'étape « Livrée » du suivi. La date limite est affichée sur votre commande et sur la page de demande de retour : elle n'est pas à calculer."),
    ("orders_delivery", "Que se passe-t-il après ma demande de retour ?", "Notre équipe l'examine et l'approuve ou la refuse en vous disant pourquoi. Si elle est approuvée, vous renvoyez l'article selon les consignes de la page de votre retour ; il est contrôlé à réception, puis le remboursement est enregistré. Un e-mail vous prévient à chaque étape."),
    ("sizes_care", "La taille ne me convient pas : puis-je échanger la pièce ?", "Il n'y a pas d'échange : le retour donne lieu à un remboursement, puis vous passez une nouvelle commande dans la taille souhaitée. Pour éviter un retour, vous pouvez réserver un essayage gratuit en magasin."),
    ("sizes_care", "Quelles pièces ne peuvent pas être retournées ?", "Les pièces confectionnées sur mesure ou personnalisées pour vous, les produits signalés comme non retournables sur leur fiche et les articles déjà retournés. Ils n'apparaissent pas dans la demande de retour."),
    ("alterations_service", "Une pièce personnalisée peut-elle être retournée ?", "Non : une pièce personnalisée pour vous ne se retourne pas. Pour ajuster une pièce qui ne tombe pas tout à fait juste, une retouche en magasin est souvent la bonne solution : réservez-la depuis votre garde-robe."),
    ("fittings_purchasing", "Comment suis-je remboursée ?", "Par virement bancaire, par CCP / BaridiMob ou en espèces en magasin, avec une référence qui vous est communiquée. Le remboursement n'est enregistré qu'après réception et contrôle de l'article ; il correspond au prix payé pour les pièces retournées, remise et TVA comprises, sans jamais dépasser ce que vous avez payé."),
    ("fittings_purchasing", "Qui paie les frais de renvoi ?", "Vous, sauf si le motif nous est imputable (article défectueux, abîmé ou non conforme à la description) : le renvoi est alors à notre charge et la livraison d'origine vous est remboursée au prorata des articles retournés."),
    ("fittings_purchasing", "Puis-je demander un retour sans compte ?", "Oui. Retrouvez votre commande avec sa référence et l'e-mail utilisé pour la passer (page « Retrouver ma commande ») : la demande et son suivi se font ensuite de la même façon qu'avec un compte."),
    ("fittings_purchasing", "Puis-je annuler ma demande de retour ?", "Oui, tant que l'article n'est pas arrivé chez nous : le bouton « Annuler la demande » se trouve sur la page de votre retour."),
]

STORIES = [  # (titre, extrait, corps, jours de publication, publiée)
    ("Le drapé, ou l'art de la fluidité", "Pourquoi certaines robes tombent mieux que d'autres.",
     "Un drapé réussi ne s'improvise pas : il tient à la matière, à la coupe dans le droit-fil et à la façon dont le tissu est monté.\nChez NAYRA, chaque pièce est essayée sur plusieurs morphologies avant d'être validée.", 3, True),
    ("Entretenir la soie au quotidien", "Quelques gestes simples pour la garder belle.",
     "La soie n'est pas fragile, elle est exigeante. Évitez le soleil direct, rangez-la sur un cintre large et privilégiez le nettoyage à sec.\nUn léger passage à la vapeur suffit souvent à lui redonner sa tenue.", 12, True),
    ("Rencontre avec l'atelier d'Alger", "Dans les coulisses des retouches.",
     "Chaque retouche est confiée à une couturière de l'atelier, qui prend vos mesures et reprend la pièce à votre taille.\nL'ourlet est la plus demandée : une longueur juste change toute la silhouette.", 25, True),
    ("Collection d'automne (brouillon)", "À publier plus tard.", "Texte en préparation.", 0, False),
]

HERO_STATS = [("58", "wilayas livrées"), ("4", "magasins"), ("100 %", "pièces essayables")]
MARQUEE = ["Livraison dans les 58 wilayas", "Essayage gratuit en magasin", "Retouches sur mesure", "Paiement en plusieurs fois", "Protection NAYRA"]
SHOWCASE = [("Coupes pensées pour vous", "Des patrons étudiés pour des silhouettes variées, validés sur plusieurs morphologies."),
            ("Matières choisies", "Soie, laine, crêpe : des tissus sélectionnés pour leur tenue et leur confort.")]
VALUES = [("bx-heart", "L'élégance accessible", "Des pièces soignées à des prix pensés pour durer."), ("bx-ruler", "La coupe juste", "Des essayages et des retouches pour que chaque pièce vous aille."),
          ("bx-map", "La proximité", "Des magasins, une équipe et une livraison dans toute l'Algérie.")]
TIMELINE = [("2019", "Les débuts", "Un premier atelier et une poignée de pièces."), ("2022", "Le premier magasin", "Ouverture à Alger : l'essayage devient possible."),
            ("2026", "Le site NAYRA", "La boutique en ligne, avec essayage et retouches réservables.")]
TEAM = [("Nadia Merabet", "Directrice de la création"), ("Karim Haddad", "Responsable des magasins"), ("Samira Boudiaf", "Atelier de retouches")]

DEMO_CUSTOMERS = [  # (identifiant, e-mail, prénom, nom, téléphone, adresse, ville, code postal, wilaya)
    ("amel_demo", "amel.demo@example.com", "Amel", "Benali", "0550 11 11 11", "5 rue des Frères Bouchama", "Alger", "16000", "16"),
    ("sara_demo", "sara.demo@example.com", "Sara", "Khelifi", "0661 22 22 22", "14 cité des Jardins", "Sétif", "19000", "19"),
    ("lina_demo", "lina.demo@example.com", "Lina", "Meziane", "0770 33 33 33", "9 avenue de l'ALN", "Oran", "31000", "31"),
]
DEMO_EMAILS = {c[1] for c in DEMO_CUSTOMERS} | {"invitee.demo@example.com", "invitee.retour.demo@example.com"}
