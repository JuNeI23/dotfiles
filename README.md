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
Hyprland, waybar et swaync sont rechargés à chaud ; kitty et rofi relisent seuls
leurs imports `~/.cache/wal/`. Le choix est persisté dans `~/.cache/current_wallpaper`.

Deux points à connaître :

- Le daemon s'appelle **`awww-daemon`**, pas `swww-daemon`. `swww` a été renommé en
  `awww` fin 2025 ; le paquet Arch `awww` *remplace* `swww` et les anciens noms de
  binaires n'existent plus, seules les options CLI sont inchangées.
- Le backend pywal est forcé sur **`colorthief`** (surchargeable via `WAL_BACKEND`).
  Le défaut de pywal (`wal`, basé sur imagemagick) plante en `IndexError` sur les
  images à faible variété chromatique, dont le wallpaper par défaut.

### Barre et panneaux de réglage

Une pastille unique centrée : date, heure, puis réseau, luminosité, son, batterie,
notifications, tray. Pas de workspaces, pas de titre de fenêtre, pas de
pourcentages — le détail vit dans les panneaux.

`quick-panel.py` fournit les panneaux son et luminosité (GTK4 + layer-shell).
Ils tournent en démon dès le login et sont réveillés par `SIGUSR1`, ce qui ramène
l'ouverture de ~500 ms à ~70 ms. Ils se referment seuls quand la souris en sort ;
`notif-panel.sh` applique le même comportement au centre swaync, qui n'expose
aucune option native pour ça.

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

Les touches multimédia et de luminosité fonctionnent nativement, y compris écran
verrouillé.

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

- **Theming GTK/Qt piloté par le wallpaper.** Obstacle connu :
  `~/.config/gtk-4.0/` n'est qu'une ferme de liens vers `~/.themes/Graphite-Dark`,
  et GTK charge ce CSS en priorité `USER (800)`, au-dessus de tout CSS applicatif.
  Ce dossier n'est volontairement pas versionné tant que le sujet n'est pas tranché.
- Duplication sur le reste de la flotte une fois `arrakis-core` figée.
