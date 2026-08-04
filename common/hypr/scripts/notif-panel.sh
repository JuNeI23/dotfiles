#!/usr/bin/env bash
# Bascule le centre de notifications et lui donne le même comportement que les
# panneaux son/luminosité : il se referme dès que la souris en sort.
#
# swaync n'expose aucune option de fermeture au survol (cf. configSchema.json) :
# on surveille donc la position du curseur depuis l'extérieur, et seulement
# tant que le panneau est ouvert.
#
#   notif-panel.sh            bascule le panneau (appelé par la cloche waybar)
#   notif-panel.sh --watch    boucle de surveillance, usage interne
#
# Bind : clic sur la cloche de waybar.

set -uo pipefail

NS="swaync-control-center"
POLL=0.1          # période de scrutation, en secondes
GRAB_TICKS=25     # ~2.5s pour amener la souris sur le panneau après ouverture
LEAVE_TICKS=4     # ~0.4s de battement avant fermeture une fois la souris sortie
WATCH_LOCK="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/notif-panel-watch.pid"

# Géométrie "x y w h" de la zone réellement visible ; vide si le panneau est fermé.
#
# La surface layer-shell de swaync s'étend sur toute la largeur de l'écran,
# même avec layer-shell-cover-screen désactivé : sa géométrie brute placerait
# le curseur « dans le panneau » où qu'il soit. On recentre donc la zone sur la
# largeur déclarée dans la config de swaync.
panel_geometry() {
    hyprctl -j layers 2>/dev/null | NS="$NS" python3 -c '
import json, os, sys
from pathlib import Path

ns = os.environ["NS"]
layer = next(
    (l for mon in json.load(sys.stdin).values()
       for level in mon.get("levels", {}).values()
       for l in level if l.get("namespace") == ns),
    None,
)
if layer is None:
    sys.exit()

width = layer["w"]
try:
    cfg = json.loads(Path.home().joinpath(".config/swaync/config.json").read_text())
    width = min(int(cfg.get("control-center-width", width)), layer["w"])
except (OSError, ValueError):
    pass

print(layer["x"] + (layer["w"] - width) // 2, layer["y"], width, layer["h"])
' 2>/dev/null
}

watch_loop() {
    local entered=0 outside=0 waited=0 geo px py pw ph cx cy
    while :; do
        sleep "$POLL"
        geo=$(panel_geometry)
        [[ -z "$geo" ]] && return          # fermé par ailleurs, plus rien à faire

        read -r px py pw ph <<<"$geo"
        read -r cx cy < <(hyprctl cursorpos 2>/dev/null | tr -d ',')
        [[ -z "${cx:-}" || -z "${cy:-}" ]] && continue

        if (( cx >= px && cx <= px + pw && cy >= py && cy <= py + ph )); then
            entered=1
            outside=0
        elif (( entered )); then
            # La souris est venue puis repartie : fermeture après le battement.
            if (( ++outside >= LEAVE_TICKS )); then
                swaync-client -cp -sw
                return
            fi
        else
            # Jamais survolé : le curseur est encore sur la barre, on patiente.
            if (( ++waited >= GRAB_TICKS )); then
                swaync-client -cp -sw
                return
            fi
        fi
    done
}

# --- Mode surveillance (relancé par le script lui-même) ---
if [[ "${1:-}" == "--watch" ]]; then
    echo $$ > "$WATCH_LOCK"
    trap 'rm -f "$WATCH_LOCK"' EXIT
    watch_loop
    exit 0
fi

# --- Mode bascule ---

# Un seul veilleur à la fois, sinon deux boucles se disputent la fermeture.
if [[ -f "$WATCH_LOCK" ]]; then
    kill "$(cat "$WATCH_LOCK")" 2>/dev/null
    rm -f "$WATCH_LOCK"
fi

swaync-client -t -sw

# Laisse la surface apparaître avant de conclure quoi que ce soit.
sleep 0.25
[[ -z "$(panel_geometry)" ]] && exit 0     # le clic a fermé le panneau

setsid "$0" --watch >/dev/null 2>&1 < /dev/null &
