#!/bin/sh
# Fait apparaître / disparaître la barre.
#
#   toggle-waybar.sh    (bind SUPER+B)
#
# On tue waybar au lieu de la masquer, et c'est délibéré : SIGUSR1 rend bien la
# barre invisible, mais son layer garde sa zone exclusive (vérifié :
# `hyprctl layers` montre toujours 1280x30 après le signal). Les fenêtres ne
# récupèrent donc pas la place — or c'est tout l'intérêt du raccourci. Seule la
# disparition du processus libère la bande réservée.
#
# Appelé par chemin absolu depuis userkeybinds.conf : Hyprland exécute ses
# `exec` avec le PATH de la session, qui ne contient pas ~/.local/bin (celui-ci
# n'est ajouté que par .zshrc, jamais lu par le compositeur).

if pgrep -x waybar >/dev/null; then
    pkill -x waybar
else
    # setsid : la barre survit à la fin de ce script, et un futur `pkill` visant
    # ce script ne l'emporte pas avec lui.
    setsid waybar >/dev/null 2>&1 &
fi
