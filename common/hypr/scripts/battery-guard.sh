#!/bin/sh
# Éteint proprement la machine avant que la batterie ne la coupe net.
#
#   battery-guard.sh    (lancé par exec-once, tourne toute la session)
#
# Pourquoi éteindre et non mettre en veille
# -----------------------------------------
# L'hibernation est impossible sur cette machine : aucun swap (`swapon` vide) et
# pas de `resume=` dans /proc/cmdline, donc rien où écrire la RAM. Et la seule
# veille disponible est `s2idle` (/sys/power/mem_sleep), qui continue de
# consommer : s'endormir à 3 % viderait le reste et perdrait tout au réveil.
# L'extinction ferme les applications proprement — c'est le seul geste sûr ici.
#
# Pas de paliers d'avertissement à 20 % ou 10 % : la LED du bouton
# d'alimentation clignote déjà sous 20 %, le matériel fait ce travail.

SEUIL=3            # % à partir duquel on déclenche
GRACE=60           # secondes avant l'extinction, annulables
SEUIL_SERRE=10     # % en dessous duquel on sonde plus souvent
POLL_LARGE=60
POLL_SERRE=15
POLL_GRACE=5       # pendant le délai de grâce, pour renoncer sans attendre

# La batterie est `BAT1` sur cette machine, pas `BAT0` : on ne code aucun nom en
# dur. Et `common/` est partagé avec le homelab, où des machines fixes chargeront
# ce même fichier — sans batterie, on sort sans rien dire.
BAT=""
for d in /sys/class/power_supply/BAT*; do
    if [ -r "$d/capacity" ] && [ -r "$d/status" ]; then
        BAT=$d
        break
    fi
done
[ -n "$BAT" ] || exit 0

sur_batterie() {
    [ "$(cat "$BAT/status" 2>/dev/null)" = "Discharging" ]
}

while :; do
    charge=$(cat "$BAT/capacity" 2>/dev/null)

    # Une lecture vide (batterie retirée à chaud) ne doit ni déclencher une
    # extinction ni faire tourner la boucle à vide.
    case "$charge" in
        ''|*[!0-9]*) sleep "$POLL_LARGE"; continue ;;
    esac

    if ! sur_batterie; then
        sleep "$POLL_LARGE"
        continue
    fi

    # `-le` et non `=` : entre deux sondages la charge peut sauter de 5 % à 2 %,
    # et un test d'égalité laisserait filer le seuil.
    if [ "$charge" -le "$SEUIL" ]; then
        # `-p` garde l'identifiant pour pouvoir *remplacer* cette notification
        # plus tard : elle est en urgence critique, donc persistante
        # (swaync : "timeout-critical": 0), et rien ne la retirerait sinon.
        id=$(notify-send -p -u critical -a "Batterie" -i battery-caution \
            "Batterie critique — ${charge} %" \
            "Extinction dans ${GRACE} secondes. Branche le secteur pour l'annuler.")

        # Le délai de grâce n'est pas un avertissement de plus : c'est ce qui
        # rend l'extinction annulable. On le découpe pour renoncer dès que le
        # secteur revient, sans faire patienter jusqu'au bout.
        reste=$GRACE
        while [ "$reste" -gt 0 ] && sur_batterie; do
            sleep "$POLL_GRACE"
            reste=$((reste - POLL_GRACE))
        done

        if sur_batterie; then
            systemctl poweroff
            exit 0
        fi

        # Secteur revenu : on remplace la notification critique par un accusé
        # discret, qui s'efface seul.
        notify-send -r "$id" -u low -a "Batterie" -i battery-caution \
            "Extinction annulée" "Le secteur est de retour."
        continue
    fi

    if [ "$charge" -le "$SEUIL_SERRE" ]; then
        sleep "$POLL_SERRE"
    else
        sleep "$POLL_LARGE"
    fi
done
