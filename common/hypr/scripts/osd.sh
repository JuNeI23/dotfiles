#!/bin/sh
# Client des touches multimédia : applique le changement et réveille l'OSD.
#
#   osd.sh volume|mic|backlight  up|down|mute
#
# Appelé par les `bindel` de userkeybinds.conf, donc à chaque répétition de
# touche — d'où l'exigence d'être court.
#
# Pourquoi du shell et non quick-panel.py
# ---------------------------------------
# Le client était d'abord écrit en Python. Mesuré sur cette machine : 70 ms par
# appel, dont 19 ms rien que pour démarrer l'interpréteur, contre 40 ms
# d'intervalle de répétition clavier (25/s). Chaque appui lançait donc un
# processus qui vivait plus longtemps que l'intervalle : ils s'empilaient,
# saturaient le CPU et privaient le démon de sa boucle principale. La jauge
# restait figée pendant tout l'appui, puis sautait d'un coup au relâchement.
# En shell, le même appel coûte ~16 ms, dont 13 pour wpctl lui-même.
#
# C'est aussi la source unique des pas : quick-panel.py n'applique plus rien,
# il ne fait qu'afficher.

set -u

CONTROL="${1:-}"
ACTION="${2:-}"

RUNTIME="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
SINK='@DEFAULT_AUDIO_SINK@'
SOURCE='@DEFAULT_AUDIO_SOURCE@'

# Pas par contrôle, en pourcentage.
#
# La luminosité passe par la courbe perceptuelle de brightnessctl (-e4), qui
# amplifie fortement en haut d'échelle : mesuré sur cette dalle, un pas de 5 %
# faisait chuter de 81 % à 65 %, soit 16 points bruts d'un seul appui. À 2 %,
# la progression devient régulière — 7 points à 81 %, 5 à 60 %, 3 à 30 %,
# 2 à 15 % — et la répétition de touche donne une variation continue.
VOLUME_STEP=5
BACKLIGHT_STEP=2

case "$CONTROL:$ACTION" in
    # -l 1.0 : plafond à 100 %, sinon wpctl laisse monter au-delà et sature.
    # Uniquement à la hausse, la baisse n'a pas besoin de borne.
    volume:up)      wpctl set-volume -l 1.0 "$SINK" "${VOLUME_STEP}%+" ;;
    volume:down)    wpctl set-volume "$SINK" "${VOLUME_STEP}%-" ;;
    volume:mute)    wpctl set-mute "$SINK" toggle ;;
    mic:up)         wpctl set-volume "$SOURCE" "${VOLUME_STEP}%+" ;;
    mic:down)       wpctl set-volume "$SOURCE" "${VOLUME_STEP}%-" ;;
    mic:mute)       wpctl set-mute "$SOURCE" toggle ;;
    # -n2 : jamais en dessous de 2 %, un écran totalement éteint donne
    # l'impression d'un plantage.
    backlight:up)   brightnessctl -q -e4 -n2 set "${BACKLIGHT_STEP}%+" ;;
    backlight:down) brightnessctl -q -e4 -n2 set "${BACKLIGHT_STEP}%-" ;;
    *)
        echo "usage: $(basename "$0") volume|mic|backlight up|down|mute" >&2
        exit 2
        ;;
esac

# Contrôle à afficher, lu par le démon à la réception du signal. Un fichier
# plutôt qu'un second signal : SIGUSR2 suffirait pour deux contrôles, pas pour
# les suivants (verrouillage majuscules, profil d'alimentation).
printf '%s' "$CONTROL" > "$RUNTIME/quick-panel-osd.req"

# Pas de démon lancé : le changement a tout de même été appliqué, seul
# l'affichage manque. Rester silencieux est le bon comportement.
[ -r "$RUNTIME/quick-panel-osd.pid" ] || exit 0
kill -USR1 "$(cat "$RUNTIME/quick-panel-osd.pid")" 2>/dev/null || exit 0
