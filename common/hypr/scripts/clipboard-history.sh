#!/usr/bin/env bash
# Historique du presse-papiers via cliphist + rofi.
# Bind : SUPER+SHIFT+V
#
# L'historique est alimenté en continu par `wl-paste --watch cliphist store`,
# lancé au démarrage de la session (voir userconfigs/startup_apps.conf).

set -euo pipefail

if ! command -v cliphist >/dev/null; then
    notify-send "Presse-papiers" "cliphist n'est pas installé" 2>/dev/null
    exit 1
fi

# cliphist list renvoie "<id>\t<aperçu>" ; on repasse la ligne choisie à
# `cliphist decode` qui retrouve le contenu réel (y compris les images).
choice=$(cliphist list | rofi -dmenu -p "Presse-papiers" -i) || exit 0
[[ -z "$choice" ]] && exit 0

printf '%s' "$choice" | cliphist decode | wl-copy
