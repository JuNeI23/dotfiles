#!/usr/bin/env bash
# Déploie la config du repo vers son emplacement réel, par liens symboliques.
#
#   ./install.sh              affiche ce qui serait fait, ne touche à rien (défaut)
#   ./install.sh --apply      applique réellement
#   ./install.sh --host <nom> force un hôte au lieu du hostname de la machine
#
# Garanties :
#   - N'installe JAMAIS de paquet. Il vérifie et affiche la commande à lancer.
#   - Tout fichier existant est déplacé dans une sauvegarde horodatée avant
#     d'être remplacé — rien n'est écrasé en silence.
#   - Idempotent : deux exécutions de suite, la seconde n'a plus rien à faire.

set -euo pipefail

DOTFILES=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
# `hostname` (paquet inetutils) n'est pas installé par défaut sur Arch :
# on lit /etc/hostname, avec la variable du shell en repli.
HOST=$(cat /etc/hostname 2>/dev/null || echo "${HOSTNAME:-}")
APPLY=0
BACKUP_DIR="$HOME/.dotfiles-backup/$(date +%Y%m%d-%H%M%S)"

# --- Sortie ---------------------------------------------------------------

if [[ -t 1 ]]; then
    B=$'\e[1m'; DIM=$'\e[2m'; GREEN=$'\e[32m'; YELLOW=$'\e[33m'; RED=$'\e[31m'; N=$'\e[0m'
else
    B=""; DIM=""; GREEN=""; YELLOW=""; RED=""; N=""
fi

title() { printf '\n%s%s%s\n' "$B" "$1" "$N"; }
ok()    { printf '  %s✓%s %s\n' "$GREEN" "$N" "$1"; }
todo()  { printf '  %s→%s %s\n' "$YELLOW" "$N" "$1"; }
warn()  { printf '  %s!%s %s\n' "$RED" "$N" "$1"; }
note()  { printf '    %s%s%s\n' "$DIM" "$1" "$N"; }

# --- Arguments ------------------------------------------------------------

while [[ $# -gt 0 ]]; do
    case "$1" in
        --apply)    APPLY=1; shift ;;
        --dry-run)  APPLY=0; shift ;;
        # Pas d'apostrophe dans ce message : bash la lit comme une ouverture de
        # quote à l'intérieur d'un ${var:?...}, même entre guillemets doubles.
        --host)     HOST="${2:?--host attend un nom de machine}"; shift 2 ;;
        -h|--help)  sed -n '2,13p' "${BASH_SOURCE[0]}" | cut -c3-; exit 0 ;;
        *)          echo "argument inconnu : $1 (voir --help)" >&2; exit 2 ;;
    esac
done

# --- Table de déploiement -------------------------------------------------
#
# Format : "<source relative au repo>:<destination absolue>"
# Les dossiers sont liés en entier : ajouter un fichier dans le repo le rend
# disponible sans repasser par ce script.

LINKS=(
    "common/hypr:$HOME/.config/hypr"
    "common/waybar:$HOME/.config/waybar"
    "common/rofi:$HOME/.config/rofi"
    "common/kitty:$HOME/.config/kitty"
    "common/wal:$HOME/.config/wal"
    "common/swaync:$HOME/.config/swaync"
    "common/gtk-3.0:$HOME/.config/gtk-3.0"
    # gtk-4.0 était une ferme de liens posée par l'installateur de Graphite.
    # On reprend la main dessus : voir l'en-tête de common/gtk-4.0/gtk.css.
    "common/gtk-4.0:$HOME/.config/gtk-4.0"
    "common/qt6ct:$HOME/.config/qt6ct"
    "common/zsh/.zshrc:$HOME/.zshrc"
    # Partie spécifique à la machine. hyprland.conf source
    # ~/.config/hypr-host/monitors.conf, identique sur toute la flotte.
    "hosts/$HOST/hypr:$HOME/.config/hypr-host"
)

# Paquets requis : "<binaire>:<paquet pacman>". Le binaire est ce qu'on teste,
# le paquet est ce qu'on affiche — les deux diffèrent parfois (eza fournit exa).
REQUIRED=(
    "Hyprland:hyprland" "waybar:waybar" "rofi:rofi" "kitty:kitty"
    "awww:awww" "wal:python-pywal16" "swaync:swaync" "hypridle:hypridle"
    "hyprlock:hyprlock" "cliphist:cliphist" "wl-copy:wl-clipboard"
    "eza:eza" "grim:grim" "brightnessctl:brightnessctl" "wpctl:wireplumber"
    "bluetoothctl:bluez-utils" "gnome-keyring-daemon:gnome-keyring"
    "hyprsunset:hyprsunset" "powerprofilesctl:power-profiles-daemon"
)

# --- Vérifications préalables --------------------------------------------

[[ -d "$DOTFILES/hosts/$HOST" ]] || {
    echo "Aucun dossier hosts/$HOST dans le repo." >&2
    echo "Hôtes connus : $(cd "$DOTFILES/hosts" && echo */)" >&2
    echo "Utilise --host <nom> pour en forcer un." >&2
    exit 1
}

title "Dépôt   : $DOTFILES"
printf '  Machine : %s\n' "$HOST"
printf '  Mode    : %s\n' \
    "$( ((APPLY)) && echo "APPLICATION" || echo "simulation (--apply pour exécuter)")"

# --- Paquets (jamais installés, seulement signalés) -----------------------

title "Paquets"
missing=()
for entry in "${REQUIRED[@]}"; do
    bin="${entry%%:*}"; pkg="${entry##*:}"
    command -v "$bin" >/dev/null || missing+=("$pkg")
done
if ((${#missing[@]})); then
    warn "${#missing[@]} paquet(s) manquant(s)"
    note "sudo pacman -S --needed ${missing[*]}"
    note "Ce script n'installe rien : lance la commande toi-même."
else
    ok "tous présents"
fi

# --- Liens ----------------------------------------------------------------

title "Liens symboliques"

changes=0

link_one() {
    local src="$DOTFILES/$1" dest="$2"
    local pretty="${dest/#$HOME/\~}"

    [[ -e "$src" ]] || { warn "$pretty — source absente : $1"; return; }

    # Déjà correct : c'est le cas nominal d'une seconde exécution.
    if [[ -L "$dest" && "$(readlink -f "$dest")" == "$(readlink -f "$src")" ]]; then
        ok "$pretty"
        return
    fi

    changes=$((changes + 1))

    # Quelque chose occupe la place : on le met de côté, on n'écrase pas.
    if [[ -e "$dest" || -L "$dest" ]]; then
        local backup="$BACKUP_DIR/${dest#"$HOME"/}"
        todo "$pretty — remplacé (sauvegarde de l'existant)"
        note "vers ${backup/#$HOME/\~}"
        if ((APPLY)); then
            mkdir -p "$(dirname "$backup")"
            mv "$dest" "$backup"
        fi
    else
        todo "$pretty — créé"
    fi

    if ((APPLY)); then
        mkdir -p "$(dirname "$dest")"
        ln -s "$src" "$dest"
    fi
}

for entry in "${LINKS[@]}"; do
    link_one "${entry%%:*}" "${entry#*:}"
done

# --- Bit exécutable -------------------------------------------------------
#
# git ne conserve que ce bit ; un clone frais doit tout de même partir sain.

title "Scripts exécutables"
non_exec=()
while IFS= read -r -d '' f; do
    [[ -x "$f" ]] || non_exec+=("$f")
done < <(find "$DOTFILES/common" -type f \( -name '*.sh' -o -name '*.py' \) -print0)

if ((${#non_exec[@]})); then
    changes=$((changes + 1))
    for f in "${non_exec[@]}"; do
        todo "chmod +x ${f#"$DOTFILES"/}"
        ((APPLY)) && chmod +x "$f"
    done
else
    ok "tous exécutables"
fi

# --- Réglages de session --------------------------------------------------
#
# Ces valeurs vivent dans dconf, pas dans un fichier versionnable. Le script les
# signale sans les écrire, dans le même esprit que la vérification des paquets :
# il dit quoi faire, il ne décide pas à ta place.

title "Réglages de session"
if command -v gsettings >/dev/null; then
    scheme=$(gsettings get org.gnome.desktop.interface color-scheme 2>/dev/null)
    if [[ "$scheme" == "'prefer-dark'" ]]; then
        ok "color-scheme = prefer-dark"
    else
        warn "color-scheme = ${scheme:-inconnu}"
        note "En GTK4, c'est ce réglage — et non gtk-theme-name — qui déclenche"
        note "le mode sombre de libadwaita. Sans lui, les applications s'affichent"
        note "en clair malgré la palette."
        note "gsettings set org.gnome.desktop.interface color-scheme prefer-dark"
    fi
else
    note "gsettings absent, vérification du mode sombre ignorée"
fi

# --- Bilan ----------------------------------------------------------------

title "Bilan"
if ((changes == 0)); then
    ok "rien à faire — le système reflète déjà le repo"
elif ((APPLY)); then
    ok "$changes changement(s) appliqué(s)"
    [[ -d "$BACKUP_DIR" ]] && note "sauvegarde : ${BACKUP_DIR/#$HOME/\~}"
    note "Recharge ensuite la session : hyprctl reload && pkill -SIGUSR2 waybar"
else
    todo "$changes changement(s) en attente — relance avec --apply"
fi
echo
