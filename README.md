# Dotfiles — flotte Arch Linux / Hyprland

Configuration système de la flotte, en cours de migration vers Arch Linux.
Direction artistique commune inspirée de Dune : moderne, épurée, finition
« Apple-like ». Chaque machine dérive ses couleurs de son propre wallpaper.

**Machine pilote : `arrakis-core`** — tout est validé ici avant d'être dupliqué.

## Structure

```
common/            config identique sur toute la flotte
  hypr/            Hyprland, hypridle, hyprlock, scripts
  waybar/          barre + panneaux
  rofi/            launcher et powermenu (uniquement ceux utilisés)
  kitty/  wal/  swaync/  gtk-3.0/  qt6ct/  zsh/
hosts/<machine>/   ce qui ne peut pas être partagé
  hypr/monitors.conf
theme/wallpapers/  source unique des images
install.sh         déploie le repo par liens symboliques
```

Le découpage est volontairement asymétrique : **le seul réglage réellement
propre à une machine est la définition des écrans**. Tout le reste est commun,
parce que les couleurs ne sont pas figées dans les fichiers — elles sont
dérivées du wallpaper à l'exécution.

## Installation sur une machine

```bash
git clone <repo> ~/dotfiles
cd ~/dotfiles
./install.sh                 # simulation : affiche ce qui serait fait
./install.sh --apply         # exécute
```

Le script :

- **n'installe jamais un paquet** — il vérifie les binaires requis et affiche la
  commande `pacman` à lancer soi-même ;
- **déplace tout fichier existant** dans `~/.dotfiles-backup/<horodatage>/`
  avant de le remplacer, jamais d'écrasement silencieux ;
- **est idempotent** : la seconde exécution ne signale plus aucun changement.
  C'est le test qui prouve que le système reflète exactement le repo.

Ajouter une machine = créer `hosts/<hostname>/hypr/monitors.conf`, puis lancer
le script. Il résout `hosts/$(cat /etc/hostname)` tout seul ; `--host <nom>`
permet de forcer.

## Features livrées

### Wallpaper & palette (`set-wallpaper.sh`)

Point d'entrée unique du thème : changer de fond d'écran change toute la palette.

| Commande | Effet |
|---|---|
| `set-wallpaper.sh` | sélecteur rofi avec miniatures (bind `SUPER+W`) |
| `set-wallpaper.sh <image>` | applique cette image |
| `set-wallpaper.sh --restore` | réapplique le dernier choix (lancé au démarrage de session) |

Chaîne : **awww** pose le fond avec transition → **pywal16** extrait la palette →
**`gen-theme.py`** en dérive les formats que pywal ne sait pas produire →
Hyprland, waybar, swaync et les applications GTK sont rechargés à chaud ; kitty et
rofi relisent seuls leurs imports `~/.cache/wal/`. Le choix est persisté dans
`~/.cache/current_wallpaper`.

Trois points à connaître :

- Le daemon s'appelle **`awww-daemon`**, pas `swww-daemon`. `swww` a été renommé en
  `awww` fin 2025 ; le paquet Arch `awww` *remplace* `swww` et les anciens noms de
  binaires n'existent plus, seules les options CLI sont inchangées.
- Le backend pywal est forcé sur **`colorthief`** (surchargeable via `WAL_BACKEND`).
  Le défaut de pywal (`wal`, basé sur imagemagick) plante en `IndexError` sur les
  images à faible variété chromatique, dont le wallpaper par défaut.
- Les applications Qt ne relisent leur palette qu'au démarrage : une fenêtre déjà
  ouverte gardera ses anciennes couleurs.

### Theming GTK / Qt / hyprlock (`gen-theme.py`)

Les templates pywal ne savent que substituer, jamais choisir. Or **l'accent ne
peut pas être un indice fixe de la palette** : selon le wallpaper, `color5` sort
tantôt en rouge vif (`#b92204`), tantôt en gris-bleu terne (`#84848a`).
`gen-theme.py` classe donc les couleurs 1 à 6 par vivacité (saturation × valeur)
et retient la plus haute. Il calcule aussi la couleur du texte posé sur l'accent
— quasi-noir ou blanc selon la luminance, seuil WCAG à 0,179 — parce qu'un blanc
systématique tombait à 3,3:1 de contraste sur les teintes sableuses.

Il écrit trois fichiers dans `~/.cache/wal/` : `colors-gtk.css`,
`colors-qt6ct.conf` et `colors-hyprlock.conf`.

**Graphite-Dark n'est plus utilisé pour GTK.** Le thème code ses couleurs en dur
dans ses règles au lieu de les dériver des couleurs nommées de libadwaita :
redéfinir `accent_bg_color` se chargeait sans la moindre erreur et ne peignait
rien. Sur la base libadwaita nue, ces mêmes noms pilotent réellement le rendu.
Le compromis est assumé : on renonce au style Graphite pour que les applications
suivent vraiment le fond d'écran. Le retour en arrière est documenté en tête de
`common/gtk-4.0/gtk.css`.

En GTK3 il n'y a pas de libadwaita, et `@define-color` ne franchit pas les
frontières de fournisseur CSS : redéfinir un nom dans la feuille utilisateur
n'atteint pas les règles d'Adwaita. `common/gtk-3.0/gtk.css` écrit donc des
règles explicites, limitées aux endroits où la couleur se voit — fond,
sélection, accent, champs de saisie.

Deux réglages qui ne sont pas des fichiers, donc non versionnables :

- `color-scheme = prefer-dark` dans dconf. **C'est lui, et non `gtk-theme-name`,
  qui déclenche le mode sombre de libadwaita en GTK4.** `install.sh` le vérifie
  et affiche la commande sans l'exécuter.
- `qt6ct.conf` contient le seul chemin absolu du repo (`color_scheme_path`) :
  qt6ct n'expand ni `~` ni les variables. À adapter si le nom d'utilisateur
  change d'une machine à l'autre.

### Barre et panneaux de réglage

Une pastille unique centrée : date, heure, puis réseau, luminosité, son, batterie,
notifications, tray. Pas de workspaces, pas de titre de fenêtre, pas de
pourcentages — le détail vit dans les panneaux.

`quick-panel.py` fournit les panneaux son et luminosité (GTK4 + layer-shell).
Ils tournent en démon dès le login et sont réveillés par `SIGUSR1`, ce qui ramène
l'ouverture de ~500 ms à ~70 ms. Ils se referment seuls quand la souris en sort ;
`notif-panel.sh` applique le même comportement au centre swaync, qui n'expose
aucune option native pour ça.

Dans le panneau son, **chaque jauge porte son propre chevron**, au bout de sa
ligne : celui de la sortie déplie les sorties, celui de l'entrée déplie les
entrées. Un sélecteur unique en bas du panneau obligeait à faire le lien
mentalement entre une liste et la jauge qu'elle commande ; là, le rapport est
immédiat. Le chevron occupe la place laissée libre par le pourcentage, donc il
ne coûte aucune hauteur : **58 px replié** — moins que les 60 px d'avant, qui
n'avaient pourtant aucun sélecteur — et 96 px les deux listes ouvertes.

Le pourcentage a disparu des panneaux : la position de la jauge le dit déjà.
Il reste dans l'OSD, où il *est* l'information.

Les listes sont reconstruites à chaque ouverture — brancher un casque ajoute une
sortie, la débrancher la retire, et une liste mise en cache serait fausse au
moment précis où elle sert. Le périphérique courant se signale par un point
plutôt que par un aplat, pour rester lisible quelle que soit la palette, et les
noms sont tronqués **au milieu** : les descriptions PipeWire partagent souvent
le même début et ne se distinguent qu'à la fin (« Stéréo analogique » contre
« HDMI »).

Les surfaces n'ont pas de bordure : un liseré clair d'un pixel dessinait un
contour net qui jurait avec la pastille de la barre, qui n'en a pas. Elles se
détachent par leur fond et leur arrondi.

### Retour visuel des touches (OSD)

Les touches volume, micro et luminosité affichent le niveau atteint en bas de
l'écran, puis s'effacent après 1,5 s — délai ré-armé à chaque appui, de sorte
qu'une rafale prolonge l'affichage au lieu de le faire clignoter.

Deux morceaux : **`osd.sh`** applique le changement et réveille le démon,
**`quick-panel.py osd`** affiche. Le contrôle à montrer transite par
`$XDG_RUNTIME_DIR/quick-panel-osd.req` plutôt que par un second signal —
`SIGUSR2` suffirait pour deux contrôles, pas pour les suivants.

| Point | Choix |
|---|---|
| Position | ancré en bas : la pastille occupe déjà le centre haut |
| Clavier | `KeyboardMode.NONE` — régler le son n'interrompt jamais une saisie |
| Jauge | non interactive, sans poignée : elle rend compte, elle ne se règle pas |
| Animation | glissement de 180 ms, décélération cubique (`QUICK_PANEL_ANIM_MS`) |

**Pourquoi le client est en shell.** Il était d'abord en Python : 70 ms par
appel, dont 19 rien que pour démarrer l'interpréteur, contre **40 ms
d'intervalle de répétition clavier**. Maintenir la touche enfoncée empilait donc
des processus plus vite qu'ils ne se terminaient ; le CPU saturait, le démon
n'avait plus sa boucle principale, et la jauge restait figée pendant tout
l'appui avant de sauter d'un coup au relâchement. En shell l'appel coûte ~22 ms,
et la jauge suit la rafale.

L'animation utilise une minuterie ordinaire, pas `add_tick_callback` : l'horloge
de trame d'un widget ne tourne pas tant que sa surface est masquée, et l'OSD
l'est entre deux appuis — l'animation serait restée figée en chemin.

### Verrouillage et mise en veille

Échelle sans chevauchement : luminosité réduite à **2 min 30**, verrouillage à
**5 min**, écran éteint à **5 min 30**, suspension à **30 min**. `grace = 0` sur
hyprlock : le mot de passe est exigé immédiatement.

### Presse-papiers

`cliphist` alimenté en continu par deux watchers `wl-paste` (texte et image),
consultable via rofi avec `SUPER+SHIFT+V`.

## Raccourcis clavier

`SUPER` est la touche de modification. Clavier **AZERTY** : les workspaces se
prennent sans SHIFT (`SUPER+&`, `SUPER+é`, …).

### Applications

| Touches | Action |
|---|---|
| `SUPER+Return` | terminal tuilé |
| `SUPER+Q` | terminal flottant |
| `SUPER+R` | lanceur d'applications |
| `SUPER+E` | gestionnaire de fichiers |
| `SUPER+F` / `SUPER+I` | Firefox / VSCodium |
| `SUPER+W` | sélecteur de wallpaper |
| `SUPER+SHIFT+V` | historique du presse-papiers |
| `SUPER+L` | verrouiller |
| `SUPER+SHIFT+E` | menu extinction (avec confirmation) |
| `SUPER+B` | masquer/afficher la barre |

### Fenêtres

| Touches | Action |
|---|---|
| `SUPER+C` | fermer |
| `SUPER+SHIFT+F` / `SUPER+CTRL+F` | plein écran total / dans les gaps |
| `SUPER+V` | basculer flottant |
| `SUPER+J` | inverser le sens de découpe |
| `SUPER+flèches` | déplacer le focus |
| `SUPER+SHIFT+flèches` | déplacer la fenêtre |
| `SUPER+CTRL+flèches` | redimensionner |
| `SUPER+clic gauche / droit` | déplacer / redimensionner à la souris |
| `SUPER+S` / `SUPER+CTRL+S` | afficher le scratchpad / y envoyer la fenêtre |
| `SUPER+SHIFT+R` | recharger Hyprland |
| `SUPER+SHIFT+M` | quitter Hyprland |

`SUPER+SHIFT+M` et non `SUPER+M` : l'ancien raccourci était collé à `SUPER+L`
(verrouiller) et fermait la session sans confirmation.

### Captures

| Touches | Action |
|---|---|
| `SUPER+SHIFT+S` | fenêtre |
| `SUPER+SHIFT+ALT+S` | région |
| `SUPER+CTRL+ALT+S` | écran entier |

Les touches volume, micro, luminosité et lecture fonctionnent y compris écran
verrouillé, et affichent un OSD en bas de l'écran.

## Sécurité

`hypr/security/permissions.conf` est réellement actif (`enforce_permissions = 1`) :
seuls `grim`, le portail xdg-desktop et `hyprpicker` peuvent capturer l'écran,
seul `hyprpm` peut charger des plugins. **Une modification de ce fichier exige un
redémarrage complet de Hyprland, un `hyprctl reload` ne suffit pas.**

`.claude/settings.json` interdit à Claude Code `pacman -S/-R`, `yay -S/-R`,
`systemctl`, `sudo` et `rm -rf`.

## Nommage des machines (univers Dune)

- `arrakis-core` — laptop principal, machine pilote
- PC fixe / homelab — à nommer

## Reste à faire

- Duplication sur le reste de la flotte une fois `arrakis-core` figée.
