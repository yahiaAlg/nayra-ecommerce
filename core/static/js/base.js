/* ===========================================================
   NAYRA — base.js
   Un seul fichier, des gestionnaires délégués. Aucune construction de DOM de l'en-tête / pied de page
   (le balisage partagé vit uniquement dans base.html). Requêtes réseau : uniquement le panier « en place » (quantité, retrait, code promo), le total « Composer ma tenue »
   et les suggestions de recherche (la recherche FAQ s'ajoute avec la page d'aide).
   Le contenu reste visible sans JavaScript : les états « à révéler » ne sont posés qu'une fois GSAP chargé.
=========================================================== */
(function () {
  'use strict';

  /* ---- Toasts : 3000 ms puis retrait du nœud 400 ms plus tard ; les erreurs restent jusqu'à fermeture ---- */
  var ICONS = { success: 'bx-check-circle', error: 'bx-x-circle', 'default': 'bx-check' };

  function removeToast(toast) {
    toast.classList.remove('show');
    setTimeout(function () { toast.remove(); }, 400);
  }

  function armToast(toast, sticky) {
    requestAnimationFrame(function () { toast.classList.add('show'); });
    if (sticky) {
      if (!toast.querySelector('.toast-close')) {
        var close = document.createElement('button');
        close.type = 'button';
        close.className = 'toast-close';
        close.setAttribute('aria-label', 'Fermer');
        close.innerHTML = '&times;';
        close.addEventListener('click', function () { removeToast(toast); });
        toast.appendChild(close);
      }
    } else {
      setTimeout(function () { removeToast(toast); }, 3000);
    }
  }

  function showToast(message, type) {
    type = type || 'default';
    var container = document.querySelector('.toast-container');
    if (!container) {
      container = document.createElement('div');
      container.className = 'toast-container';
      container.setAttribute('aria-live', 'polite');
      document.body.appendChild(container);
    }
    var toast = document.createElement('div');
    toast.className = 'toast ' + type;
    toast.innerHTML = '<i class="bx ' + (ICONS[type] || ICONS['default']) + '" aria-hidden="true"></i><span></span>';
    toast.querySelector('span').textContent = message;
    container.appendChild(toast);
    armToast(toast, type === 'error');
  }
  window.showToast = showToast;

  /* ---- Barres d'onglets défilantes (mobile) : l'onglet actif est ramené dans la zone visible, sans faire défiler la page ---- */
  function revealActiveTab(bar) {
    var on = bar && bar.querySelector('.active');
    if (!on || bar.scrollWidth <= bar.clientWidth) return;
    var b = bar.getBoundingClientRect(), t = on.getBoundingClientRect();
    bar.scrollLeft += (t.left - b.left) - (bar.clientWidth - t.width) / 2;
  }

  /* ---- Onglets : activation par nom (clic, lien « avis », ancre #reviews) ---- */
  function activateTab(name) {
    var tabBtn = document.querySelector('.product-tab[data-tab="' + name + '"]');
    var panel = document.getElementById('tab-' + name);
    if (!tabBtn || !panel) return;
    tabBtn.closest('.product-tabs').querySelectorAll('.product-tab').forEach(function (t) {
      var on = t === tabBtn;
      t.classList.toggle('active', on);
      t.setAttribute('aria-selected', on ? 'true' : 'false');
    });
    panel.parentElement.querySelectorAll('.product-tab-content').forEach(function (c) { c.classList.toggle('active', c === panel); });
    revealActiveTab(tabBtn.closest('.product-tabs'));
  }

  /* ---- Tiroir de filtres (≤ 860 px) : un voile, Échap ferme, le focus revient au bouton ---- */
  function setFilterDrawer(open) {
    var aside = document.querySelector('.catalog-aside');
    if (!aside) return;
    var scrim = document.querySelector('.drawer-scrim');
    if (!scrim) {
      scrim = document.createElement('div');
      scrim.className = 'drawer-scrim';
      document.body.appendChild(scrim);
    }
    aside.classList.toggle('is-open', open);
    scrim.classList.toggle('is-open', open);
    document.body.classList.toggle('menu-open', open);
    var opener = document.querySelector('[data-filter-open]');
    if (opener) opener.setAttribute('aria-expanded', open ? 'true' : 'false');
    if (open) { var close = aside.querySelector('[data-filter-close]'); if (close) close.focus(); }
    else if (opener) { opener.focus({ preventScroll: true }); }
  }
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && document.querySelector('.catalog-aside.is-open')) setFilterDrawer(false);
  });

  /* ---- Délégation de clics ---- */
  document.addEventListener('click', function (e) {
    /* Quantité (+ / −), plancher 1 */
    var qtyBtn = e.target.closest('[data-qty-btn]');
    if (qtyBtn) {
      var wrap = qtyBtn.closest('.qty-selector');
      var input = wrap && wrap.querySelector('input[type=number]');
      if (input) {
        var delta = parseInt(qtyBtn.getAttribute('data-qty-btn'), 10) || 0;
        var min = parseInt(input.min, 10) || 1;
        input.value = Math.max(min, (parseInt(input.value, 10) || min) + delta);
        input.dispatchEvent(new Event('change', { bubbles: true }));
      }
      return;
    }

    /* Galerie : une vignette fait défiler la piste CSS scroll-snap jusqu'à sa photo */
    var thumb = e.target.closest('.pg-thumb');
    if (thumb) {
      var track = document.getElementById('galleryTrack');
      if (track) track.scrollTo({ left: (parseInt(thumb.dataset.slide, 10) || 0) * track.clientWidth, behavior: 'smooth' });
      return;
    }

    /* Lien « n avis » : ouvre l'onglet Avis */
    var opener = e.target.closest('[data-open-tab]');
    if (opener) { activateTab(opener.dataset.openTab); }

    /* Tiroir de filtres (mobile) */
    if (e.target.closest('[data-filter-open]')) { setFilterDrawer(true); return; }
    if (e.target.closest('[data-filter-close]') || e.target.closest('.drawer-scrim')) { setFilterDrawer(false); return; }

    /* Barre d'achat : sans taille choisie, le bouton amène sur le choix de taille ; sinon il envoie le formulaire */
    var stickyBtn = e.target.closest('#stickyBtn');
    if (stickyBtn) {
      var pform = document.getElementById('addToCartForm');
      var needsSize = stickyBtn.dataset.needsSize === '1' && !(pform && pform.querySelector('input[data-size-radio]:checked'));
      if (needsSize) {
        var group = document.getElementById('sizeGroup');
        if (group) {
          group.scrollIntoView({ behavior: 'smooth', block: 'center' });
          group.querySelectorAll('.size-field').forEach(function (f) { f.classList.add('is-attention'); setTimeout(function () { f.classList.remove('is-attention'); }, 1400); });
          var firstSize = group.querySelector('input'); if (firstSize) setTimeout(function () { firstSize.focus({ preventScroll: true }); }, 500);
        }
        showToast('Veuillez choisir une taille.', 'error');
      } else if (pform) { pform.requestSubmit(document.getElementById('mainAddBtn')); }
      return;
    }

    /* Onglets du produit */
    var tab = e.target.closest('.product-tab');
    if (tab) { if (tab.tagName === 'A') e.preventDefault(); activateTab(tab.dataset.tab); return; }

    /* Accordéon (FAQ) */
    var header = e.target.closest('.accordion-header');
    if (header) {
      var item = header.closest('.accordion-item');
      var open = !item.classList.contains('open');
      item.classList.toggle('open', open);
      header.setAttribute('aria-expanded', open ? 'true' : 'false');
      return;
    }
  });

  /* ---- Un envoi à la fois : le bouton se désactive et affiche un spinner (évite les doubles commandes) ---- */
  document.addEventListener('submit', function (e) {
    var form = e.target;
    if (form.hasAttribute('data-no-lock') || form.hasAttribute('data-newsletter')) return;
    var btns = Array.prototype.slice.call(form.querySelectorAll('button[type=submit].btn-primary-n, button[type=submit][data-lock]'));
    /* Boutons hors du <form> mais reliés par form="id" (récapitulatifs « Composer ma tenue » et « Vérification ») */
    if (form.id) btns = btns.concat(Array.prototype.slice.call(document.querySelectorAll('button[type=submit][form="' + form.id + '"]')));
    if (btns.length) {
      setTimeout(function () { btns.forEach(function (btn) { btn.disabled = true; btn.classList.add('is-submitting'); }); }, 0);
    }
  });
  window.addEventListener('pageshow', function (e) {
    if (e.persisted) {
      document.querySelectorAll('button.is-submitting').forEach(function (b) { b.disabled = false; b.classList.remove('is-submitting'); });
    }
  });

  /* ---- Filtres : le formulaire GET se renvoie à chaque changement (URL partageable).
     Dans le tiroir mobile, on applique d'un coup avec le bouton « Voir les n résultats » ;
     le tri (hors du <form>, relié par l'attribut `form`) s'applique toujours tout de suite. ---- */
  document.addEventListener('change', function (e) {
    var form = e.target.form;
    if (!form || !form.hasAttribute('data-autosubmit')) return;
    var inDrawer = form.hasAttribute('data-drawer') && window.matchMedia('(max-width: 860px)').matches && form.contains(e.target);
    if (inDrawer) return;
    form.submit();
  });
  document.addEventListener('input', function (e) {
    var range = e.target.closest && e.target.closest('input[data-range-output]');
    if (range) {
      var out = document.getElementById(range.dataset.rangeOutput);
      if (out) out.textContent = formatDA(range.value);
    }
  });

  /* « 6 900 DA » : espace fine insécable pour les milliers, unité après, sans décimale sur un montant entier
     (même règle que le filtre serveur `price` ; ici uniquement pour de l'arithmétique d'affichage). */
  function formatDA(value) {
    var n = Number(value) || 0;
    var whole = Math.abs(n - Math.round(n)) < 0.005;
    var text = (whole ? Math.round(n).toString() : n.toFixed(2));
    var parts = text.split('.');
    parts[0] = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, '\u202f');
    return parts.join(',') + '\u00a0DA';
  }

  document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('.product-tabs, .dept-tabs').forEach(revealActiveTab);

    /* Toasts rendus par le serveur */
    document.querySelectorAll('.toast-container .toast').forEach(function (toast) {
      armToast(toast, toast.hasAttribute('data-sticky'));
    });

    /* Menu mobile */
    var burger = document.getElementById('navBurger');
    var menu = document.getElementById('mobileMenu');
    var nav = document.getElementById('siteNav');
    if (burger && menu) {
      var setMenu = function (open) {
        if (open && nav) menu.style.setProperty('--mm-top', Math.round(nav.getBoundingClientRect().bottom) + 'px');
        menu.classList.toggle('is-open', open);
        burger.classList.toggle('is-open', open);
        document.body.classList.toggle('menu-open', open);
        burger.setAttribute('aria-expanded', open ? 'true' : 'false');
        burger.setAttribute('aria-label', open ? 'Fermer le menu' : 'Ouvrir le menu');
      };
      burger.addEventListener('click', function () { setMenu(!menu.classList.contains('is-open')); });
      menu.addEventListener('click', function (e) { if (e.target.closest('a')) setMenu(false); });
      document.addEventListener('keydown', function (e) { if (e.key === 'Escape') setMenu(false); });
      window.addEventListener('resize', function () { if (window.innerWidth > 860) setMenu(false); });
    }

    /* En-tête : se compacte après 60 px de défilement */
    if (nav) {
      var onScroll = function () { nav.classList.toggle('is-compact', window.scrollY > 60); };
      window.addEventListener('scroll', onScroll, { passive: true });
      onScroll();
    }

    /* Barre d'achat collante : visible quand les boutons principaux quittent l'écran */
    var sticky = document.getElementById('stickyPurchase');
    var anchor = document.getElementById('purchaseAnchor');
    if (sticky && anchor && 'IntersectionObserver' in window) {
      var stickyBtnEl = document.getElementById('stickyBtn');
      new IntersectionObserver(function (entries) {
        var show = !entries[0].isIntersecting && entries[0].boundingClientRect.top < 0;
        sticky.classList.toggle('is-visible', show);
        sticky.setAttribute('aria-hidden', show ? 'false' : 'true');
        if (stickyBtnEl) stickyBtnEl.tabIndex = show ? 0 : -1;
      }, { rootMargin: '0px 0px 100000px 0px' }).observe(anchor);  // couvre aussi un saut direct sous l'ancre
    }

    /* Galerie : la piste scroll-snap met à jour la vignette active et le compteur */
    var track = document.getElementById('galleryTrack');
    if (track) {
      var thumbs = document.querySelectorAll('.pg-thumb');
      var cur = document.getElementById('pgCur');
      track.addEventListener('scroll', function () {
        var i = Math.round(track.scrollLeft / (track.clientWidth || 1));
        thumbs.forEach(function (t, n) { t.classList.toggle('active', n === i); });
        if (cur) cur.textContent = i + 1;
      }, { passive: true });
    }

    /* Choix de variantes : étiquettes « Couleur : … » / « Taille : … », total avec options (arithmétique locale,
       aucune requête), libellé de la barre d'achat */
    var pform = document.getElementById('addToCartForm');
    if (pform) {
      var base = parseFloat((document.getElementById('pdpPrice') || {}).dataset ? document.getElementById('pdpPrice').dataset.base : '0') || 0;
      var refresh = function () {
        var colorRadio = pform.querySelector('input[data-color-radio]:checked');
        var colorName = pform.querySelector('[data-color-name]');
        if (colorRadio && colorName) colorName.textContent = colorRadio.value;
        var sizeRadio = pform.querySelector('input[data-size-radio]:checked');
        var sizeName = pform.querySelector('[data-size-name]');
        if (sizeName) sizeName.textContent = sizeRadio ? sizeRadio.value : 'à choisir';
        var stickySize = document.querySelector('[data-sticky-size]');
        if (stickySize && pform.querySelector('input[data-size-radio]')) stickySize.textContent = sizeRadio ? 'Taille ' + sizeRadio.value : 'Taille à choisir';
        var sbtn = document.getElementById('stickyBtn');
        if (sbtn && sbtn.dataset.needsSize === '1') sbtn.textContent = sizeRadio ? 'Ajouter au panier' : 'Choisir ma taille';
        var delta = 0;
        pform.querySelectorAll('input[data-option-group]:checked').forEach(function (r) { delta += parseFloat(r.dataset.delta) || 0; });
        var totalWrap = document.getElementById('pdpTotalWrap');
        if (totalWrap) {
          totalWrap.hidden = delta === 0;
          var tot = document.getElementById('pdpTotal'); if (tot) tot.textContent = formatDA(base + delta);
        }
        var sp = document.getElementById('stickyPrice'); if (sp) sp.textContent = formatDA(base + delta);
      };
      pform.addEventListener('change', refresh);
      refresh();
    }

    /* Ancre #reviews (après publication d'un avis) : ouvre l'onglet Avis */
    if (window.location.hash === '#reviews') activateTab('reviews');
    if (window.location.hash === '#garde-robe') activateTab('wardrobe');  /* menu du compte : /compte/#garde-robe */

    /* ---- Retouches : la carte choisie s'accentue (le bouton radio reste la source de vérité, sans JS aussi) ---- */
    document.querySelectorAll('.svc-types input[type=radio]').forEach(function (r) {
      r.addEventListener('change', function () {
        r.closest('.svc-types').querySelectorAll('.svc-type').forEach(function (c) { c.classList.toggle('active', c.contains(r) && r.checked); });
      });
    });

    /* ---- Suppression : confirmation avant l'envoi (sans JS, le POST part directement) ---- */
    document.querySelectorAll('form[data-confirm]').forEach(function (f) {
      f.addEventListener('submit', function (e) { if (!window.confirm(f.dataset.confirm)) e.preventDefault(); });
    });

    /* ---- Inscription : critères du mot de passe cochés pendant la frappe (le serveur reste l'autorité) ---- */
    var pwRules = document.querySelector('[data-password-rules]');
    var pwInput = pwRules && document.getElementById(pwRules.dataset.passwordRules);
    if (pwInput) {
      pwRules.hidden = false;
      var tests = { length: function (v) { return v.length >= 8; }, upper: function (v) { return /[A-Z]/.test(v); }, digit: function (v) { return /[0-9]/.test(v); }, special: function (v) { return /[^A-Za-z0-9]/.test(v); } };
      pwInput.addEventListener('input', function () {
        pwRules.querySelectorAll('[data-rule]').forEach(function (li) { li.classList.toggle('met', tests[li.dataset.rule](pwInput.value)); });
      });
    }

    /* ---- Recherche : suggestions pendant la frappe (AJAX n° 3). Sans JS, Entrée charge la grille de résultats. ---- */
    var sForm = document.getElementById('searchForm');
    var sInput = sForm && sForm.querySelector('[data-suggest-input]');
    var sList = document.getElementById('suggestList');
    if (sForm && sInput && sList && 'fetch' in window) {
      var sTimer = null, sCtrl = null, sItems = [], sActive = -1;
      var closeSuggest = function () {
        sList.hidden = true; sList.innerHTML = ''; sItems = []; sActive = -1;
        sInput.setAttribute('aria-expanded', 'false'); sInput.removeAttribute('aria-activedescendant');
      };
      var setActive = function (i) {
        sItems.forEach(function (li, n) { li.classList.toggle('is-active', n === i); li.setAttribute('aria-selected', n === i ? 'true' : 'false'); });
        sActive = i;
        if (i >= 0) sInput.setAttribute('aria-activedescendant', sItems[i].id); else sInput.removeAttribute('aria-activedescendant');
      };
      var openSuggest = function () { sList.hidden = false; sInput.setAttribute('aria-expanded', 'true'); };
      var showSkeleton = function () {
        sList.innerHTML = '';
        for (var k = 0; k < 3; k++) {
          var sk = document.createElement('li'); sk.className = 'suggest-skeleton'; sk.setAttribute('role', 'presentation');
          sk.innerHTML = '<span class="skeleton"></span>'; sList.appendChild(sk);
        }
        sItems = []; openSuggest();
      };
      var renderSuggest = function (results) {
        sList.innerHTML = ''; sItems = []; sActive = -1;
        if (!results.length) {
          var none = document.createElement('li'); none.className = 'suggest-empty'; none.setAttribute('role', 'presentation');
          none.textContent = 'Aucune suggestion'; sList.appendChild(none); openSuggest(); return;
        }
        results.forEach(function (r, n) {
          var li = document.createElement('li'); li.id = 'suggest-' + n; li.setAttribute('role', 'option'); li.setAttribute('aria-selected', 'false');
          var a = document.createElement('a'); a.href = r.url;
          var name = document.createElement('span'); name.className = 'suggest-name'; name.textContent = r.name;
          var kind = document.createElement('span'); kind.className = 'suggest-kind'; kind.textContent = r.product_type === 'accessory' ? 'Accessoire' : 'Vêtement';
          var price = document.createElement('span'); price.className = 'suggest-price'; price.textContent = formatDA(parseFloat(r.price));
          a.appendChild(name); a.appendChild(kind); a.appendChild(price); li.appendChild(a); sList.appendChild(li); sItems.push(li);
        });
        openSuggest();
      };
      var fetchSuggest = function () {
        var q = sInput.value.trim();
        if (q.length < 2) { closeSuggest(); return; }
        if (sCtrl) sCtrl.abort();
        sCtrl = new AbortController();
        var typeRadio = sForm.querySelector('input[name=type]:checked');
        var url = sForm.dataset.suggestUrl + '?q=' + encodeURIComponent(q) + '&type=' + encodeURIComponent(typeRadio ? typeRadio.value : 'all');
        showSkeleton();
        fetch(url, { signal: sCtrl.signal, headers: { 'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json' } })
          .then(function (res) { if (!res.ok) throw new Error('http'); return res.json(); })
          .then(function (data) { if (sInput.value.trim() === q) renderSuggest(data.results || []); })
          .catch(function (err) { if (err.name !== 'AbortError') closeSuggest(); });
      };
      sInput.addEventListener('input', function () { clearTimeout(sTimer); sTimer = setTimeout(fetchSuggest, 200); });
      sInput.addEventListener('keydown', function (e) {
        if (sList.hidden || !sItems.length) { if (e.key === 'Escape') closeSuggest(); return; }
        if (e.key === 'ArrowDown') { e.preventDefault(); setActive((sActive + 1) % sItems.length); }
        else if (e.key === 'ArrowUp') { e.preventDefault(); setActive((sActive - 1 + sItems.length) % sItems.length); }
        else if (e.key === 'Escape') { closeSuggest(); }
        else if (e.key === 'Enter' && sActive >= 0) { e.preventDefault(); window.location.href = sItems[sActive].querySelector('a').href; }
      });
      document.addEventListener('click', function (e) { if (!sForm.contains(e.target)) closeSuggest(); });
    }
    if (sForm) {
      sForm.querySelectorAll('input[name=type]').forEach(function (r) { r.addEventListener('change', function () { sForm.submit(); }); });
    }

    /* ---- Comparer : lien partageable (sélection au focus ; bouton « Copier » seulement si le JS tourne) ---- */
    document.querySelectorAll('[data-select-all]').forEach(function (inp) { inp.addEventListener('focus', function () { inp.select(); }); });
    document.querySelectorAll('[data-copy-target]').forEach(function (btn) {
      var target = document.getElementById(btn.dataset.copyTarget);
      if (!target) return;
      btn.hidden = false;
      btn.addEventListener('click', function () {
        var done = function () { showToast('Lien copié.', 'success'); };
        var legacyCopy = function () {
          target.select();
          try { if (document.execCommand('copy')) done(); } catch (err) { /* le lien reste sélectionné : copie à la main */ }
        };
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(target.value).then(done, legacyCopy);
        } else { legacyCopy(); }
      });
    });

    /* ---- Suivi : copier le numéro ; Facture : imprimer (boutons cachés tant que le JS ne tourne pas) ---- */
    document.querySelectorAll('[data-copy-text]').forEach(function (btn) {
      var src = document.getElementById(btn.dataset.copyText);
      if (!src || !navigator.clipboard) return;
      btn.hidden = false;
      btn.addEventListener('click', function () {
        navigator.clipboard.writeText(src.textContent.trim()).then(function () { showToast('Numéro copié.', 'success'); });
      });
    });
    document.querySelectorAll('[data-print]').forEach(function (btn) {
      btn.hidden = false;
      btn.addEventListener('click', function () { window.print(); });
    });

    /* ---- Composer ma tenue : total courant (AJAX n° 2), un aller-retour par choix d'option ou d'accessoire ---- */
    var lform = document.querySelector('form[data-look-form]');
    if (lform) {
      var lSummary = document.getElementById('lookSummary');
      var lLines = document.getElementById('lookLines');
      var lTotal = document.getElementById('lookTotal');
      var lBar = document.getElementById('lookBarTotal');
      var lCtrl = null, lTimer = null;
      var paintTotal = function (data) {
        if (!lLines || !lTotal) return;
        lLines.innerHTML = '';
        (data.lines || []).forEach(function (line, n) {
          var amount = parseFloat(line.price) || 0;
          var li = document.createElement('li');
          var a = document.createElement('span'); a.textContent = line.label;
          var b = document.createElement('span');
          b.textContent = n === 0 ? formatDA(amount) : (amount < 0 ? '−' : '+') + formatDA(Math.abs(amount));
          li.appendChild(a); li.appendChild(b); lLines.appendChild(li);
        });
        var total = formatDA(parseFloat(data.total) || 0);
        lTotal.textContent = total; if (lBar) lBar.textContent = total;
      };
      var refreshTotal = function () {
        if (!('fetch' in window)) return;
        if (lCtrl) lCtrl.abort();
        lCtrl = new AbortController();
        var params = new URLSearchParams();
        params.set('product_id', lform.dataset.productId);
        lform.querySelectorAll('input[data-option-group]:checked').forEach(function (r) { params.append('option', r.value); });
        lform.querySelectorAll('input[data-accessory]:checked').forEach(function (r) { params.append('accessory', r.value); });
        if (lSummary) lSummary.classList.add('is-loading');
        fetch(lform.dataset.totalUrl + '?' + params.toString(), { signal: lCtrl.signal, headers: { 'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json' } })
          .then(function (res) { if (!res.ok) throw new Error('http'); return res.json(); })
          .then(function (data) { paintTotal(data); if (lSummary) lSummary.classList.remove('is-loading'); })
          .catch(function (err) {
            if (err.name === 'AbortError') return;
            if (lSummary) lSummary.classList.remove('is-loading');
            showToast('Le total n’a pas pu être mis à jour.', 'error');
          });
      };
      lform.addEventListener('change', function (e) {
        var t = e.target;
        if (t.matches('input[data-color-radio]')) { var cn = lform.querySelector('[data-color-name]'); if (cn) cn.textContent = t.value; }
        if (t.matches('input[data-size-radio]')) { var sn = lform.querySelector('[data-size-name]'); if (sn) sn.textContent = t.value; }
        if (t.matches('input[data-option-group], input[data-accessory]')) { clearTimeout(lTimer); lTimer = setTimeout(refreshTotal, 120); }
      });
    }

    /* ---- Panier : quantité, retrait, code promo « en place » (AJAX n° 1). Sans JS : trois vrais POST + redirection. ---- */
    var cartPage = document.querySelector('[data-cart-page]');
    var csrfOf = function (form) { var t = form.querySelector('input[name=csrfmiddlewaretoken]'); return t ? t.value : ''; };
    var ajaxPost = function (form, extra) {
      var body = new FormData(form);
      if (extra) Object.keys(extra).forEach(function (k) { body.set(k, extra[k]); });
      return fetch(form.action, { method: 'POST', body: body, headers: { 'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json', 'X-CSRFToken': csrfOf(form) }, credentials: 'same-origin' })
        .then(function (res) { return res.json().then(function (data) { data._status = res.status; return data; }); });
    };
    var setText = function (selector, text) { document.querySelectorAll(selector).forEach(function (n) { n.textContent = text; }); };
    var paintBadge = function (count) {
      document.querySelectorAll('[data-badge=cart]').forEach(function (b) { b.textContent = count; b.hidden = !count; });
    };
    var paintSummary = function (sum, promoCode) {
      if (!sum) return;
      setText('[data-sum=subtotal]', formatDA(parseFloat(sum.subtotal)));
      setText('[data-sum=total]', formatDA(parseFloat(sum.total)));
      setText('[data-sum=vat]', formatDA(parseFloat(sum.vat_amount)));
      var ship = sum.shipping_known ? (parseFloat(sum.shipping_cost) === 0 ? 'Offerte' : formatDA(parseFloat(sum.shipping_cost))) : 'Calculée selon votre wilaya';
      setText('[data-sum=shipping]', ship);
      var discount = parseFloat(sum.discount_amount) || 0;
      document.querySelectorAll('[data-sum-row=discount]').forEach(function (row) { row.hidden = !discount; });
      setText('[data-sum=discount]', '−' + formatDA(discount));
      if (promoCode !== undefined) setText('[data-promo-label]', promoCode ? ' (' + promoCode + ')' : '');
    };
    var markLoading = function (on) {
      var aside = document.querySelector('[data-cart-summary]');
      if (aside) aside.classList.toggle('is-loading', on);
    };
    var paintLineCount = function (n) {
      setText('[data-line-count]', n);
      setText('[data-line-noun]', n === 1 ? 'article' : 'articles');
    };
    if (cartPage && 'fetch' in window) {
      var qtyTimers = {};
      document.addEventListener('change', function (e) {
        var input = e.target;
        if (!input.matches || !input.matches('[data-qty-form] input[name=quantity]')) return;
        var form = input.form, line = input.closest('[data-cart-line]');
        clearTimeout(qtyTimers[line.dataset.itemId]);
        qtyTimers[line.dataset.itemId] = setTimeout(function () {
          markLoading(true); line.classList.add('is-updating');
          ajaxPost(form).then(function (data) {
            markLoading(false); line.classList.remove('is-updating');
            if (!data.ok) { input.value = input.dataset.prev; showToast((data.errors && data.errors[0]) || 'La quantité n’a pas pu être modifiée.', 'error'); return; }
            input.value = data.quantity; input.dataset.prev = data.quantity;
            var total = line.querySelector('[data-line-total]'); if (total) total.textContent = formatDA(parseFloat(data.line_total));
            paintSummary(data.summary); paintBadge(data.cart_count);
          }).catch(function () { markLoading(false); line.classList.remove('is-updating'); input.value = input.dataset.prev; showToast('La quantité n’a pas pu être modifiée.', 'error'); });
        }, 250);
      });
      document.addEventListener('submit', function (e) {
        var form = e.target;
        if (form.matches('[data-qty-form]')) { e.preventDefault(); form.querySelector('input[name=quantity]').dispatchEvent(new Event('change', { bubbles: true })); return; }
        if (form.matches('[data-remove-form]')) {
          e.preventDefault();
          var line = form.closest('[data-cart-line]');
          markLoading(true); line.classList.add('is-updating');
          ajaxPost(form).then(function (data) {
            if (!data.ok) throw new Error('remove');
            if (data.empty) { window.location.reload(); return; }
            line.remove(); markLoading(false);
            paintSummary(data.summary, data.promo_code); paintBadge(data.cart_count); paintLineCount(data.line_count);
            showToast('Article retiré de votre panier.', 'success');
          }).catch(function () { markLoading(false); line.classList.remove('is-updating'); showToast('L’article n’a pas pu être retiré.', 'error'); });
          return;
        }
        if (form.matches('[data-promo-form]')) {
          e.preventDefault();
          var field = form.querySelector('input[name=code]');
          if (!field.value.trim()) { showToast('Ce code promo n’est pas valide.', 'error'); return; }
          markLoading(true);
          ajaxPost(form).then(function (data) {
            markLoading(false);
            if (!data.ok) { showToast((data.errors && data.errors[0]) || 'Ce code promo n’est pas valide.', 'error'); return; }
            paintSummary(data.summary, data.promo_code);
            var note = form.querySelector('[data-promo-applied]');
            if (note) { note.hidden = false; var c = note.querySelector('[data-promo-code]'); if (c) c.textContent = data.promo_code; }
            field.value = '';
            showToast(data.message || 'Code promo appliqué.', 'success');
          }).catch(function () { markLoading(false); showToast('Le code promo n’a pas pu être vérifié.', 'error'); });
        }
      });
    }

    /* ---- Tunnel : récapitulatif repliable sur mobile ; frais de livraison qui suivent la wilaya (aucune requête) ---- */
    var summaryDetails = document.querySelector('[data-summary-details]');
    if (summaryDetails && window.matchMedia('(max-width: 860px)').matches) summaryDetails.removeAttribute('open');

    var deliveryForm = document.querySelector('[data-delivery-form]');
    var deliveryData = document.getElementById('deliveryOptionsData');
    if (deliveryForm && deliveryData) {
      var feesByWilaya = {};
      try { feesByWilaya = JSON.parse(deliveryData.textContent); } catch (err) { feesByWilaya = {}; }
      var wilayaSelect = deliveryForm.querySelector('select[name=wilaya]');
      var paintDelivery = function () {
        var options = feesByWilaya[wilayaSelect.value] || null;
        ['standard', 'express', 'desk'].forEach(function (method) {
          var found = options && options.filter(function (o) { return o.method === method; })[0];
          var fee = deliveryForm.querySelector('[data-delivery-fee=' + method + ']');
          var est = deliveryForm.querySelector('[data-delivery-estimate=' + method + ']');
          if (fee) fee.textContent = found ? (parseFloat(found.fee) === 0 ? 'Offerte' : formatDA(parseFloat(found.fee))) : 'Calculée selon votre wilaya';
          if (est) est.textContent = found ? found.estimate : 'Estimée à la confirmation';
        });
      };
      if (wilayaSelect) { wilayaSelect.addEventListener('change', paintDelivery); paintDelivery(); }
    }

    /* Paiement échelonné : carte uniquement, le choix se vide quand on change de mode */
    var payForm = document.querySelector('[data-payment-form]');
    if (payForm) {
      var plan = payForm.querySelector('[data-installment]');
      var syncPlan = function () {
        if (!plan) return;
        var card = payForm.querySelector('input[data-card-method]');
        var on = !!(card && card.checked);
        plan.hidden = !on;
        if (!on) { var sel = plan.querySelector('select'); if (sel) sel.value = ''; }
      };
      payForm.addEventListener('change', function (e) { if (e.target.name === 'payment_method') syncPlan(); });
      syncPlan();
    }

    /* Erreurs de formulaire : le champ pointe vers son message (lecteurs d'écran) */
    document.querySelectorAll('[data-error-for]').forEach(function (err) {
      var field = document.getElementById(err.dataset.errorFor);
      if (!field) return;
      if (!err.id) err.id = 'err-' + err.dataset.errorFor;
      field.setAttribute('aria-describedby', ((field.getAttribute('aria-describedby') || '') + ' ' + err.id).trim());
      field.setAttribute('aria-invalid', 'true');
    });

    /* Calculette de paiement échelonné (spéc. 6.15) : même formule que programs.utils.calculate_monthly_payment, à partir des
       données embarquées dans la page. Sans JavaScript, le formulaire GET donne le même résultat côté serveur. */
    var calcForm = document.querySelector('form[data-installment-calc]');
    var calcPlansEl = document.getElementById('installmentPlans');
    var calcProductsEl = document.getElementById('installmentProducts');
    if (calcForm && calcPlansEl && calcProductsEl) {
      var calcPlans = JSON.parse(calcPlansEl.textContent), calcProducts = JSON.parse(calcProductsEl.textContent);
      var calcOut = document.querySelector('[data-calc-result]');
      var calcBtn = calcForm.querySelector('[data-calc-submit]');
      if (calcBtn) calcBtn.hidden = true;
      var setCalc = function (key, text) { var n = calcOut.querySelector('[data-calc="' + key + '"]'); if (n) n.textContent = text; };
      var runCalc = function () {
        var product = calcProducts.filter(function (p) { return String(p.id) === calcForm.elements.product.value; })[0];
        var plan = calcPlans.filter(function (p) { return String(p.term_months) === calcForm.elements.term_months.value; })[0];
        if (!product || !plan) { calcOut.hidden = true; return; }
        var price = parseFloat(product.price);
        var down = Math.max(0, Math.min(parseFloat(calcForm.elements.down_payment.value) || 0, price));
        var financed = price - down, apr = parseFloat(plan.apr) || 0, n = plan.term_months, monthly;
        if (apr > 0 && financed > 0) { var r = apr / 1200, f = Math.pow(1 + r, n); monthly = financed * r * f / (f - 1); }
        else { monthly = financed / n; }
        monthly = Math.round(monthly * 100) / 100;
        setCalc('piece_price', formatDA(price)); setCalc('down_payment', formatDA(down)); setCalc('amount_financed', formatDA(financed));
        setCalc('apr', String(apr).replace('.', ',') + '\u00a0%'); setCalc('term_months', n);
        setCalc('total_cost', formatDA(Math.round((down + monthly * n) * 100) / 100)); setCalc('monthly_payment', formatDA(monthly));
        calcOut.hidden = false;
      };
      calcForm.addEventListener('input', runCalc);
      calcForm.addEventListener('change', runCalc);
      calcForm.addEventListener('submit', function (e) { e.preventDefault(); runCalc(); });
    }

    /* Contact : les onglets de service sont de vrais liens (?service=) ; avec JavaScript, ils changent le champ caché sans recharger */
    var deptInput = document.querySelector('form input[name=department]');
    if (deptInput) {
      document.querySelectorAll('.dept-tab[data-dept]').forEach(function (tab) {
        tab.addEventListener('click', function (e) {
          e.preventDefault();
          document.querySelectorAll('.dept-tab').forEach(function (t) { t.classList.remove('active'); t.removeAttribute('aria-current'); });
          tab.classList.add('active'); tab.setAttribute('aria-current', 'true');
          deptInput.value = tab.dataset.dept;
          revealActiveTab(tab.closest('.dept-tabs'));
        });
      });
    }

    /* Centre d'aide : recherche en direct (AJAX n° 4). Même correspondance que `?q=` (content.utils.search_faq) ; le JSON est
       transformé en nœuds DOM avec textContent : jamais de innerHTML sur un texte saisi en admin. */
    var faqForm = document.querySelector('form[data-faq-search]');
    var faqResults = document.querySelector('[data-faq-results]');
    var faqCount = document.querySelector('[data-faq-count]');
    if (faqForm && faqResults) {
      var faqInput = faqForm.querySelector('input[name=q]'), faqTimer, faqSeq = 0;
      var el = function (tag, cls, text) { var n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
      var plural = function (n, word) { return n + ' ' + word + (n > 1 ? 's' : ''); };
      var renderFaq = function (data) {
        var frag = document.createDocumentFragment();
        if (!data.categories.length) {
          var empty = el('div', 'empty-state'), arch = el('div', 'empty-arch');
          arch.setAttribute('aria-hidden', 'true'); arch.appendChild(el('i', 'bx bx-search-alt'));
          var back = el('a', 'btn-primary-n', 'Voir toutes les questions'); back.href = faqForm.getAttribute('action');
          empty.appendChild(arch); empty.appendChild(el('h3', '', 'Aucune réponse ne correspond à votre recherche'));
          empty.appendChild(el('p', '', 'Essayez un autre mot, ou écrivez-nous : nous vous répondons.')); empty.appendChild(back);
          frag.appendChild(empty);
        }
        data.categories.forEach(function (cat) {
          var section = el('section', 'faq-group'), h3 = el('h3'), list = el('div', 'faq-list');
          h3.id = 'cat-' + cat.value; var icon = el('i', 'bx ' + cat.icon); icon.setAttribute('aria-hidden', 'true');
          h3.appendChild(icon); h3.appendChild(document.createTextNode(cat.label));
          cat.items.forEach(function (item) {
            var d = el('details', 'faq-item'), sum = el('summary', '', item.question), chev = el('i', 'bx bx-chevron-down');
            chev.setAttribute('aria-hidden', 'true'); sum.appendChild(chev); d.appendChild(sum); d.appendChild(el('p', '', item.answer)); list.appendChild(d);
          });
          section.appendChild(h3); section.appendChild(list); frag.appendChild(section);
        });
        faqResults.textContent = ''; faqResults.appendChild(frag);
        if (faqCount) faqCount.textContent = data.query ? plural(data.count, 'résultat') + ' pour « ' + data.query + ' »' : plural(data.count, 'question');
      };
      faqInput.addEventListener('input', function () {
        var q = faqInput.value.trim(), seq = ++faqSeq;
        var url = new URL(window.location.href);
        if (q) url.searchParams.set('q', q); else url.searchParams.delete('q');
        history.replaceState(null, '', url);
        clearTimeout(faqTimer);
        faqTimer = setTimeout(function () {
          fetch(faqForm.dataset.searchUrl + '?q=' + encodeURIComponent(q), { headers: { 'X-Requested-With': 'XMLHttpRequest' } })
            .then(function (r) { return r.json(); })
            .then(function (data) { if (seq === faqSeq) renderFaq(data); })
            .catch(function () { /* hors ligne : la liste affichée reste valable ; Entrée recharge la page */ });
        }, 200);
      });
    }

    /* Newsletter : confirmation côté navigateur uniquement (rien n'est enregistré — spéc. 5.3) */
    document.querySelectorAll('form[data-newsletter]').forEach(function (form) {
      form.addEventListener('submit', function (e) {
        e.preventDefault();
        var field = form.querySelector('input[type=email]');
        if (field && field.checkValidity() && field.value) {
          showToast('Merci ! Votre inscription est prise en compte.', 'success');
          form.reset();
        } else {
          showToast('Saisissez une adresse e-mail valide.', 'error');
        }
      });
    });

    /* Groupes d'options (une seule option par groupe) : repliés dans le champ répété `options` à l'envoi,
       juste avant le POST normal du navigateur. Aucune requête réseau. */
    document.querySelectorAll('form[data-add-to-cart-form]').forEach(function (form) {
      form.addEventListener('submit', function () {
        form.querySelectorAll('[data-option-bridge]').forEach(function (n) { n.remove(); });
        form.querySelectorAll('input[type=radio][data-option-group]:checked').forEach(function (radio) {
          var hidden = document.createElement('input');
          hidden.type = 'hidden';
          hidden.name = 'options';
          hidden.value = radio.value;
          hidden.setAttribute('data-option-bridge', '');
          form.appendChild(hidden);
        });
      });
    });

    /* ---- Révélations GSAP : seulement sur les gabarits éditoriaux qui chargent GSAP ---- */
    var reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (typeof gsap !== 'undefined' && typeof ScrollTrigger !== 'undefined' && !reduced) {
      gsap.registerPlugin(ScrollTrigger);
      document.documentElement.classList.add('reveal-ready');

      gsap.utils.toArray('[data-reveal]').forEach(function (el, i) {
        gsap.to(el, {
          opacity: 1, y: 0, duration: .8, ease: 'power3.out', delay: (i % 4) * .08,
          scrollTrigger: { trigger: el, start: 'top 88%', once: true }
        });
      });
      gsap.utils.toArray('[data-reveal-arch]').forEach(function (el) {
        gsap.to(el, {
          clipPath: 'inset(0% 0% 0% 0%)', duration: 1.2, ease: 'power3.out',
          scrollTrigger: { trigger: el, start: 'top 90%', once: true }
        });
      });
      gsap.utils.toArray('[data-reveal-img]').forEach(function (el) {
        var img = el.querySelector('img');
        if (img) gsap.to(img, { scale: 1, duration: 1.2, ease: 'power3.out', scrollTrigger: { trigger: el, start: 'top 90%', once: true } });
      });
      gsap.utils.toArray('.split-line').forEach(function (el) {
        var span = el.querySelector('span');
        if (span) gsap.to(span, { y: 0, duration: .9, ease: 'power3.out', scrollTrigger: { trigger: el, start: 'top 92%', once: true } });
      });
    }
  });
})();
