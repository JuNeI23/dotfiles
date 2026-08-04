#!/usr/bin/env bash
# Point d'entrée unique du thème : change le wallpaper ET toute la palette qui
# en découle (Hyprland, waybar, kitty, rofi, GTK, Qt).
#
# Usage :
#   set-wallpaper.sh                 -> sélecteur rofi avec miniatures
#   set-wallpaper.sh <image>         -> applique cette image
#   set-wallpaper.sh --restore       -> réapplique le dernier wallpaper (au démarrage)
#
# Bind : SUPER+W

set -euo pipefail

WALLPAPER_DIR="${WALLPAPER_DIR:-$HOME/dotfiles/theme/wallpapers}"
STATE_FILE="$HOME/.cache/current_wallpaper"
TRANSITION_FPS=60
# Backend d'extraction des couleurs. Le défaut de pywal ("wal", via imagemagick)
# plante en IndexError sur les images à faible variété chromatique : il renvoie
# moins de 16 couleurs et pywal indexe dans le vide. `colorthief` est le seul
# backend disponible ici qui traite tous les wallpapers du dossier sans échouer
# (les autres — haishoku, colorz, *colorthief rapides — ne sont pas installés
# dans le venv pipx de pywal16).
BACKEND="${WAL_BACKEND:-colorthief}"
TRANSITION_TYPE=grow
TRANSITION_DURATION=1.2

die() {
    echo "set-wallpaper: $1" >&2
    command -v notify-send >/dev/null && notify-send "Wallpaper" "$1"
    exit 1
}

# --- Sélection de l'image ------------------------------------------------

pick_with_rofi() {
    [[ -d "$WALLPAPER_DIR" ]] || die "dossier introuvable : $WALLPAPER_DIR"

    local entries=()
    while IFS= read -r -d '' img; do
        # format rofi : <libellé>\0icon\x1f<chemin de l'icône>
        entries+=("$(printf '%s\0icon\x1f%s' "$(basename "${img%.*}")" "$img")")
    done < <(find "$WALLPAPER_DIR" -type f \
                  \( -iname '*.jpg' -o -iname '*.jpeg' -o -iname '*.png' -o -iname '*.webp' \) \
                  -print0 | sort -z)

    [[ ${#entries[@]} -eq 0 ]] && die "aucune image dans $WALLPAPER_DIR"

    local chosen
    chosen=$(printf '%s\n' "${entries[@]}" | rofi -dmenu -i -show-icons -p "Wallpaper") || exit 0
    [[ -z "$chosen" ]] && exit 0

    find "$WALLPAPER_DIR" -type f -name "${chosen}.*" -print -quit
}

case "${1:-}" in
    --restore)
        [[ -f "$STATE_FILE" ]] || exit 0        # rien à restaurer, pas une erreur
        WALLPAPER=$(<"$STATE_FILE")
        ;;
    "")
        WALLPAPER=$(pick_with_rofi)
        ;;
    *)
        WALLPAPER="$1"
        ;;
esac

[[ -f "$WALLPAPER" ]] || die "fichier introuvable : $WALLPAPER"
WALLPAPER=$(realpath "$WALLPAPER")

# --- Application du fond -------------------------------------------------

# awww est le successeur direct de swww (même auteur, projet renommé fin 2025).
# Le paquet Arch `awww` remplace `swww` et fournit `awww` / `awww-daemon` :
# les anciens noms de binaires n'existent plus, seules les options sont identiques.
if command -v awww >/dev/null; then
    # Démarre le daemon s'il ne tourne pas encore (idempotent).
    awww query >/dev/null 2>&1 || { awww-daemon & sleep 0.5; }
    awww img "$WALLPAPER" \
        --transition-type "$TRANSITION_TYPE" \
        --transition-fps "$TRANSITION_FPS" \
        --transition-duration "$TRANSITION_DURATION"
else
    die "awww n'est pas installé (pacman -S awww)"
fi

# --- Génération de la palette --------------------------------------------

# -n : pywal ne touche pas au wallpaper, c'est le rôle d'awww.
# -q : pas de sortie parasite au démarrage de session.
wal -i "$WALLPAPER" -n -q --backend "$BACKEND" \
    || die "pywal a échoué sur cette image (backend $BACKEND)"

# pywal ne sait produire que des substitutions. Les cibles GTK, Qt et hyprlock
# demandent en plus de *choisir* une couleur d'accent — voir l'en-tête du script.
"$(dirname "$0")/gen-theme.py" || die "génération du thème GTK/Qt/hyprlock échouée"

echo "$WALLPAPER" > "$STATE_FILE"

# --- Rechargement des consommateurs de la palette -------------------------

# Hyprland : recharge decorations.conf, qui source ~/.cache/wal/colors-hyprland.conf
hyprctl reload >/dev/null 2>&1 || true

# Waybar : SIGUSR2 = rechargement à chaud (config + CSS)
pkill -SIGUSR2 waybar 2>/dev/null || true

# Centre de notifications : recharge sa CSS
command -v swaync-client >/dev/null && swaync-client -rs >/dev/null 2>&1 || true

# Applications GTK : elles surveillent ~/.config/gtk-*/gtk.css, mais pas les
# fichiers que celui-ci importe. C'est justement l'import (~/.cache/wal/) qui
# vient de changer, donc rien ne se déclencherait. On touche les feuilles pour
# réveiller le moniteur de fichiers.
touch -c ~/.config/gtk-3.0/gtk.css ~/.config/gtk-4.0/gtk.css 2>/dev/null || true

# kitty et rofi n'ont rien à faire : kitty surveille ses fichiers inclus
# (auto_reload_config) et rofi relit son thème à chaque ouverture.
#
# Les applications Qt ne relisent leur palette qu'au démarrage : qt6ct pointe
# vers ~/.cache/wal/colors-qt6ct.conf, mais une fenêtre déjà ouverte gardera
# ses anciennes couleurs jusqu'à sa prochaine exécution.

command -v notify-send >/dev/null && \
    notify-send -i "$WALLPAPER" "Thème mis à jour" "$(basename "$WALLPAPER")"
