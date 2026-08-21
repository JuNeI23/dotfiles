#!/usr/bin/env bash
#
# Déploiement de l'écran de connexion vers /etc/greetd.
#
#   sudo ./common/greetd/deploy.sh            simulation (défaut)
#   sudo ./common/greetd/deploy.sh --apply    écrit les fichiers de thème
#   sudo ./common/greetd/deploy.sh --apply --switch
#                                             ...et bascule greetd sur regreet
#
# Pourquoi une copie et pas des liens symboliques, contrairement à tout le
# reste du dépôt : l'utilisateur `greeter` a `/` pour dossier personnel, et
# /home/duke-junei est en 0700. Un lien vers ~/dotfiles serait illisible pour
# lui — et il le serait au pire moment, celui où l'on ne peut plus se connecter
# pour le réparer. Le prix à payer est qu'il faut relancer ce script après avoir
# modifié le thème ou changé de wallpaper ; c'est écrit dans le README.
#
# À relancer notamment après `set-wallpaper.sh` : le greeter ne peut pas lire
# ~/.cache/wal, sa palette et son fond sont des copies.

set -euo pipefail

APPLY=0
SWITCH=0
for arg in "$@"; do
    case "$arg" in
        --apply)  APPLY=1 ;;
        --switch) SWITCH=1 ;;
        -h|--help)
            sed -n '3,20p' "$0" | sed 's/^# \?//'
            exit 0 ;;
        *)
            echo "Option inconnue : $arg" >&2
            exit 2 ;;
    esac
done

# --- Repères ---------------------------------------------------------------

DOTFILES="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
GREETD_DIR=/etc/greetd

# Le script tourne sous sudo, mais la palette et le wallpaper appartiennent à
# l'utilisateur : c'est son home qu'il faut lire, pas celui de root.
TARGET_USER="${SUDO_USER:-$USER}"
TARGET_HOME="$(getent passwd "$TARGET_USER" | cut -d: -f6)"

# `hostname` (inetutils) n'est pas installé sur la flotte.
HOST="$(cat /etc/hostname)"

WAL_DIR="$TARGET_HOME/.cache/wal"
PALETTE="$WAL_DIR/colors-gtk.css"
WAL_POINTER="$WAL_DIR/wal"          # chemin du wallpaper courant, écrit par pywal
MONITORS="$DOTFILES/hosts/$HOST/hypr/monitors.conf"

# --- Sorties ---------------------------------------------------------------

bold=$'\e[1m'; dim=$'\e[2m'; green=$'\e[32m'; yellow=$'\e[33m'; red=$'\e[31m'; off=$'\e[0m'
title() { printf '\n%s%s%s\n' "$bold" "$1" "$off"; }
ok()    { printf '  %s✓%s %s\n' "$green" "$off" "$1"; }
warn()  { printf '  %s!%s %s\n' "$yellow" "$off" "$1"; }
die()   { printf '  %s✗%s %s\n' "$red" "$off" "$1" >&2; exit 1; }
note()  { printf '    %s%s%s\n' "$dim" "$1" "$off"; }

# --- Vérifications préalables ----------------------------------------------

title "Écran de connexion — $HOST"
printf '  Dépôt   : %s\n' "$DOTFILES"
printf '  Palette : %s\n' "$TARGET_USER"
printf '  Mode    : %s\n' \
    "$( ((APPLY)) && echo "écriture$( ((SWITCH)) && echo " + bascule du greeter")" || echo "simulation (--apply pour écrire)")"

title "Vérifications"

[[ $EUID -eq 0 ]] || die "à lancer avec sudo : /etc/greetd n'est pas accessible autrement"
command -v regreet >/dev/null || die "regreet absent — sudo pacman -S greetd-regreet"
command -v greetd  >/dev/null || die "greetd absent"
[[ -d $GREETD_DIR ]] || die "$GREETD_DIR n'existe pas"
[[ -f $MONITORS ]] || die "pas de définition d'écrans pour cet hôte : $MONITORS"
[[ -f $PALETTE ]] || die "palette absente : $PALETTE (lancer set-wallpaper.sh d'abord)"
[[ -f $WAL_POINTER ]] || die "wallpaper courant inconnu : $WAL_POINTER absent"

WALLPAPER="$(cat "$WAL_POINTER")"
[[ -f $WALLPAPER ]] || die "wallpaper introuvable : $WALLPAPER"
ok "regreet, greetd, palette et wallpaper en place"

# --- Écriture ---------------------------------------------------------------

# Écrit $2 dans le fichier $1, mais seulement si le contenu change : un
# déploiement qui ne change rien doit le dire, c'est ce qui rend le script
# rejouable sans crainte.
install_content() {
    local dest="$1" content="$2" label="$3"
    if [[ -f $dest ]] && [[ "$(cat "$dest")" == "$content" ]]; then
        ok "$label ${dim}(inchangé)${off}"
        return
    fi
    if ((APPLY)); then
        printf '%s' "$content" > "$dest"
        chmod 0644 "$dest"
        ok "$label ${dim}(écrit)${off}"
    else
        warn "$label ${dim}(à écrire)${off}"
    fi
}

title "Fichiers de thème"

install_content "$GREETD_DIR/hyprland.conf" \
    "$(cat "$DOTFILES/common/greetd/hyprland.conf")" \
    "hyprland.conf ${dim}(compositeur du greeter)${off}"

install_content "$GREETD_DIR/monitors.conf" \
    "$(cat "$MONITORS")" \
    "monitors.conf ${dim}(depuis hosts/$HOST)${off}"

install_content "$GREETD_DIR/regreet.toml" \
    "$(cat "$DOTFILES/common/greetd/regreet.toml")" \
    "regreet.toml"

# La feuille du greeter est la concaténation de trois morceaux : la palette du
# wallpaper, le mappage libadwaita de la flotte, puis les règles propres au
# greeter. Concaténation et non @import : en GTK, `@define-color` ne franchit
# pas les frontières entre fournisseurs de style — et un @import vers le dossier
# personnel serait de toute façon illisible pour `greeter`.
#
# La ligne @import de gtk-4.0/gtk.css est retirée : elle pointe vers
# ~/.cache/wal en relatif, ce qui n'a aucun sens une fois le fichier dans /etc.
CSS="$(
    printf '/* Généré par common/greetd/deploy.sh — ne pas éditer à la main. */\n\n'
    cat "$PALETTE"
    printf '\n'
    grep -v '^@import' "$DOTFILES/common/gtk-4.0/gtk.css"
    printf '\n'
    cat "$DOTFILES/common/greetd/regreet.css"
)"
install_content "$GREETD_DIR/regreet.css" "$CSS" "regreet.css ${dim}(palette + mappage + greeter)${off}"

# Le fond est copié sans extension : la flotte a des wallpapers JPEG et PNG, et
# GTK reconnaît le format à son contenu, pas à son nom. Un `background.jpg` qui
# contient un PNG marcherait, mais mentirait à la première relecture.
BG_DEST="$GREETD_DIR/background"
if [[ -f $BG_DEST ]] && cmp -s "$WALLPAPER" "$BG_DEST"; then
    ok "background ${dim}(inchangé)${off}"
elif ((APPLY)); then
    install -m 0644 "$WALLPAPER" "$BG_DEST"
    ok "background ${dim}(copié depuis $(basename "$WALLPAPER"))${off}"
else
    warn "background ${dim}(à copier depuis $(basename "$WALLPAPER"))${off}"
fi

# --- Bascule du greeter -----------------------------------------------------

CONFIG="$GREETD_DIR/config.toml"
BACKUP="$GREETD_DIR/config.toml.avant-regreet"

title "Greeter actif"

CURRENT_CMD="$(grep -E '^\s*command\s*=' "$CONFIG" | head -1 | cut -d'"' -f2 || true)"
printf '  Actuel  : %s\n' "${CURRENT_CMD:-<illisible>}"

WANTED_CMD='dbus-run-session start-hyprland -- -c /etc/greetd/hyprland.conf'

if [[ $CURRENT_CMD == "$WANTED_CMD" ]]; then
    ok "greetd lance déjà regreet"
elif ((SWITCH)); then
    if ((APPLY)); then
        # La sauvegarde n'est écrite qu'une fois : rejouer le script après un
        # aller-retour ne doit pas remplacer la config tuigreet d'origine par
        # une copie de la config regreet.
        [[ -f $BACKUP ]] || { cp -a "$CONFIG" "$BACKUP"; ok "sauvegarde → $(basename "$BACKUP")"; }
        # On ne réécrit que la ligne `command` du bloc [default_session] : le VT
        # et l'utilisateur restent ceux que l'administrateur a choisis.
        sed -i "s|^\(\s*command\s*=\s*\).*|\1\"$WANTED_CMD\"|" "$CONFIG"
        ok "greetd bascule sur regreet"
    else
        warn "greetd basculerait sur regreet ${dim}(--apply pour le faire)${off}"
    fi
else
    warn "greeter inchangé ${dim}(--switch pour basculer sur regreet)${off}"
fi

# --- Retour en arrière ------------------------------------------------------

title "En cas de problème"
note "L'écran de connexion est la seule pièce qui peut rendre la machine"
note "inaccessible. La sortie de secours est un VT :"
note ""
note "  Ctrl+Alt+F2   ouvre une console (logind en crée une à la demande)"
note "  sudo cp $BACKUP $CONFIG"
note "  sudo systemctl restart greetd"
note ""
note "tuigreet reste installé : la config sauvegardée redevient valable telle"
note "quelle, sans rien réinstaller."

if ((APPLY)) && ((SWITCH)); then
    printf '\n  %sRien n'\''est actif tant que greetd n'\''a pas redémarré.%s\n' "$bold" "$off"
    note "Vérifie d'abord : sudo -u greeter regreet --demo  (rendu seul, sans greetd)"
    note "Puis, une fois convaincu : sudo systemctl restart greetd"
    note "…ce qui ferme la session en cours. Autrement, au prochain redémarrage."
fi

printf '\n'
