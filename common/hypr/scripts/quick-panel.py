#!/usr/bin/env python3
"""Panneaux de réglage rapide et OSD — surfaces Wayland ancrées sur la barre.

    quick-panel.py sound        bascule le panneau son (sortie + entrée)
    quick-panel.py brightness   bascule le panneau luminosité
    quick-panel.py bluetooth    bascule le panneau bluetooth
    quick-panel.py wifi         bascule le panneau wifi
    quick-panel.py power        bascule le panneau des profils d'énergie
    quick-panel.py osd          affiche l'OSD du dernier contrôle demandé
    quick-panel.py <mode> --daemon
                                démarre le démon sans afficher le panneau
                                (lancé au démarrage de session)

Les touches multimédia n'appellent pas ce script mais `osd.sh`, qui applique le
changement et signale le démon. Démarrer un interpréteur Python à chaque
répétition de touche coûtait plus cher que l'intervalle de répétition lui-même :
voir l'en-tête d'osd.sh.

Fonctionne en démon : importer GTK coûte ~270 ms, ce qui rendait chaque
ouverture perceptiblement lente. Le premier appel crée le processus et la
fenêtre ; les suivants ne font que lui envoyer SIGUSR1, et l'affichage est
alors immédiat. Le démon est lancé au démarrage de session (startup_apps.conf)
pour que même le premier clic soit instantané.

Le panneau se referme tout seul quand la souris en sort, ou avec Échap. L'OSD,
lui, ne se survole pas : il s'efface après un court délai, ré-armé à chaque appui.

Construit avec GTK4 + gtk4-layer-shell, déjà présents sur la machine.
Les couleurs viennent de la palette pywal du wallpaper courant, comme la barre.
"""
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

# ── Chemin « client » ─────────────────────────────────────────────────
# Tout ce bloc s'exécute AVANT le moindre import GTK, et c'est délibéré :
# un simple clic sur la barre ne fait qu'envoyer un signal au démon. Charger
# GTK pour ça coûtait 270 ms sur 500 ms d'ouverture perçue.

RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))


def lock_path(mode: str) -> Path:
    return RUNTIME / f"quick-panel-{mode}.pid"


def signal_daemon(lock: Path) -> bool:
    """Bascule le panneau d'un démon déjà lancé. False s'il n'y en a pas."""
    if not lock.exists():
        return False
    try:
        pid = int(lock.read_text())
        # Un démon tué brutalement laisse son verrou derrière lui, et le noyau
        # finit par réattribuer son PID. On vérifie donc que le processus visé
        # est bien ce script avant de lui envoyer un signal.
        cmdline = Path(f"/proc/{pid}/cmdline").read_bytes().decode(errors="replace")
        if Path(__file__).name not in cmdline:
            lock.unlink(missing_ok=True)
            return False
        os.kill(pid, signal.SIGUSR1)
        return True
    except (ValueError, ProcessLookupError, FileNotFoundError, OSError):
        lock.unlink(missing_ok=True)              # verrou périmé
        return False


SINK = "@DEFAULT_AUDIO_SINK@"
SOURCE = "@DEFAULT_AUDIO_SOURCE@"

# Contrôles que l'OSD sait afficher.
OSD_CONTROLS = ("volume", "mic", "backlight")


def request_path() -> Path:
    """Contrôle à afficher au prochain SIGUSR1, écrit par osd.sh.

    Un fichier plutôt qu'un second signal : SIGUSR2 suffirait pour deux
    contrôles, pas pour les suivants (verrouillage majuscules, alimentation)."""
    return RUNTIME / "quick-panel-osd.req"


def parse_mode() -> str:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    return args[0] if args else "sound"


_MODE = parse_mode()

if _MODE not in ("sound", "brightness", "bluetooth", "wifi", "power", "osd"):
    print(
        f"usage: {Path(sys.argv[0]).name} "
        "[sound|brightness|bluetooth|wifi|power|osd] [--daemon]",
        file=sys.stderr,
    )
    sys.exit(2)

if "--daemon" not in sys.argv and signal_daemon(lock_path(_MODE)):
    sys.exit(0)

# ── Chemin « démon » ──────────────────────────────────────────────────
# Aucun démon ne tourne pour ce mode : ce processus va le devenir.

# gtk4-layer-shell doit être chargé AVANT libwayland-client. Via PyGObject,
# l'ordre de linkage ne peut pas être imposé : la bibliothèque doit donc être
# préchargée. Le démon étant lancé une seule fois par session, ce redémarrage
# ne coûte rien en usage courant.
_PRELOAD = "/usr/lib/libgtk4-layer-shell.so"
if _PRELOAD not in os.environ.get("LD_PRELOAD", "") and os.path.exists(_PRELOAD):
    os.environ["LD_PRELOAD"] = ":".join(
        filter(None, [_PRELOAD, os.environ.get("LD_PRELOAD", "")])
    )
    os.execv(sys.executable, [sys.executable, *sys.argv])

import json  # noqa: E402
import re  # noqa: E402
import time  # noqa: E402
import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import (  # noqa: E402
    Gtk,
    Gdk,
    Gio,
    GLib,
    Pango,
    Gtk4LayerShell as LayerShell,
)

WAL_COLORS = Path.home() / ".cache/wal/colors-waybar.css"

# Délai de grâce avant fermeture quand la souris sort : traverser le panneau
# en diagonale ou passer d'une jauge à l'autre ne doit pas le faire disparaître.
CLOSE_DELAY_MS = 350

# À l'ouverture, le curseur est encore sur l'icône de la barre, pas sur le
# panneau : on laisse ce délai pour l'y amener. Passé ce temps sans survol,
# le panneau se referme seul.
GRAB_DELAY_MS = 2500

# L'OSD s'efface seul. Le délai est ré-armé à chaque appui : une rafale de
# touches prolonge l'affichage au lieu de le faire clignoter.
OSD_HIDE_MS = 1500

# Ancré en bas, pas en haut : la pastille occupe déjà le centre haut, et un
# OSD posé par-dessus masquerait l'heure au moment où on règle le son.
OSD_MARGIN_BOTTOM = 90
OSD_WIDTH = 230

# Durée du glissement de la jauge vers sa nouvelle valeur. Sans ça, le
# remplissage se téléporte : la valeur est juste, mais l'œil ne suit pas le
# mouvement et l'ensemble paraît saccadé.
# Réglable par QUICK_PANEL_ANIM_MS, pour ajuster le ressenti sans éditer le
# script — et pour pouvoir ralentir l'animation quand on veut l'observer.
ANIM_MS = int(os.environ.get("QUICK_PANEL_ANIM_MS", "180"))
ANIM_FRAME_MS = 16      # ~60 images par seconde

# Après une action à la souris, on laisse ce délai avant de réanimer la jauge :
# animer pendant que l'utilisateur fait glisser la poignée ferait lutter
# l'animation contre le geste.
ANIM_INHIBIT_MS = 400

# Glyphes Nerd Font, cohérents avec ceux de la barre.
ICON_VOL = ["\U000f057f", "\U000f0580", "\U000f057e"]   # volume low / medium / high
ICON_MUTE = "\U000f075f"
ICON_MIC = "\U000f036c"
ICON_MIC_MUTE = "\U000f036d"
ICON_SUN = "\U000f05a8"                                  # white-balance-sunny
ICON_CHEVRON_DOWN = "\U000f0140"
ICON_CHEVRON_UP = "\U000f0143"
ICON_DOT = "\U000f09de"                                  # circle-medium
ICON_BT = "\U000f00af"                                   # bluetooth
ICON_BT_ON = "\U000f00b1"                                # bluetooth-connect
ICON_BT_OFF = "\U000f00b2"                               # bluetooth-off
ICON_WIFI = ["\U000f091f", "\U000f0922", "\U000f0925", "\U000f0928"]  # wifi-strength-1..4
ICON_WIFI_NONE = "\U000f092f"                            # wifi-strength-outline
ICON_WIFI_OFF = "\U000f092d"                             # wifi-strength-off
ICON_LOCK = "\U000f033e"                                 # lock
ICON_MOON = "\U000f0594"                                 # weather-night

# ── Filtre lumière bleue (hyprsunset) ─────────────────────────────────
# La jauge porte une *intensité*, pas des kelvins : à gauche l'écran est neutre,
# à droite il est au plus chaud. Afficher la température ferait l'inverse — une
# valeur basse réchauffe — ce qui est vrai en physique et contre-intuitif à
# l'usage.
SUNSET_NEUTRAL_K = 6500
SUNSET_WARMEST_K = 2500

# `hyprctl hyprsunset temperature` renvoie la DERNIÈRE température posée, même
# après `identity` : mesuré, il répond encore 3000 alors que l'écran est revenu
# au neutre. L'état du démon ne sait donc pas dire « filtre coupé » — c'est
# pourquoi le nôtre fait autorité et vit dans ce fichier.
SUNSET_STATE = (
    Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))
    / "quick-panel"
    / "sunset.json"
)

# Le démon vérifie l'horaire à cette cadence. Une minute suffit : c'est la
# résolution du réglage lui-même.
SUNSET_TICK_S = 60

# Pas de réglage des heures. 30 min plutôt que 15 : deux fois moins de clics
# pour traverser la plage, et personne ne planifie un filtre au quart d'heure.
SUNSET_STEP_MIN = 30

# Largeur de l'interrupteur « Planifié ». Doit rester égale au `min-width` de
# `switch.mini` dans la feuille CSS : c'est elle qui donne le retrait des lignes
# d'heure, pour qu'elles s'alignent sur le libellé de l'interrupteur.
SUNSET_SWITCH_W = 26

# Le scan s'arrête de lui-même : `bluetoothctl --timeout` est le garde-fou.
# Une découverte laissée active parce qu'on a oublié le panneau ouvert tient la
# radio éveillée et se paie sur la batterie.
BT_SCAN_SECONDS = 20
BT_SCAN_POLL_MS = 1500

# `bluetoothctl` répond en quelques dizaines de millisecondes quand le service
# tourne, et jamais quand il est arrêté. Ce délai n'est donc pas une marge de
# lenteur mais un plafond de blocage : c'est le temps que le panneau met, au
# pire, à conclure que le bluetooth ne répond pas.
BT_TIMEOUT = 0.8

# Plafond de la liste des appareils trouvés : 5 lignes de 21px. Au-delà, elle
# défile plutôt que d'étirer le panneau. À recalculer si `button.device` change
# de hauteur, sinon la liste coupe une ligne en deux.
BT_FOUND_MAX_H = 105

# Plafond de la liste des réseaux : 8 lignes de 21px. Une cinquantaine de
# réseaux sont visibles d'ici, le panneau ne peut pas les étaler.
WIFI_LIST_MAX_H = 168

# Temps accordé à `nmcli -w` pour aboutir une connexion. Association,
# poignée de main WPA et DHCP prennent couramment 5 à 10 s ; au-delà de 25,
# c'est que ça n'arrivera pas.
WIFI_CONNECT_WAIT = 25

# Fichier de passage du mot de passe vers nmcli (voir `connect_new`).
WIFI_SECRET = RUNTIME / "quick-panel-wifi.secret"

# Repli si pywal n'a jamais tourné.
FALLBACK_COLORS = """
@define-color background #16161a;
@define-color foreground #f5f5f7;
"""

CSS = """
window.quick-panel {
    background: transparent;
}

.panel {
    /* Fond repris du wallpaper via pywal, comme la pastille de waybar.
     *
     * Sans bordure : le liseré clair d'un pixel dessinait un contour net qui
     * jurait avec la pastille de la barre, qui n'en a pas. La surface se
     * détache par son fond et son arrondi, pas par un trait. */
    background: alpha(@background, 0.88);
    border-radius: 14px;
    padding: 6px 12px;
}

/* Glyphe de tête de ligne.
 *
 * Volontairement plus discret que dans la barre : ici il identifie la jauge,
 * il n'a pas à la concurrencer.
 *
 * min-width calé sur la largeur réelle du dessin, mesurée : les glyphes du
 * jeu Nerd Font sont monospacés — 8px à 13px de fonte, 9px à 15px — quel que
 * soit le symbole. Réserver davantage ne protégeait d'aucun saut au
 * changement d'icône, cela ne faisait que creuser un vide avant la jauge. */
/* 10px et non 8 : c'est la largeur du bouton d'icône du panneau son. Les deux
   doivent coïncider, sinon la jauge de la luminosité — dont le glyphe est un
   simple label, sans bouton — ne démarre pas au même endroit que les autres. */
.glyph {
    font-family: "JetBrainsMono Nerd Font";
    font-size: 13px;
    color: #f5f5f7;
    min-width: 10px;
}

/* L'OSD garde des glyphes pleins : la surface est petite et fugace, l'icône
   y est le repère principal, pas un simple libellé de ligne. */
.osd .glyph {
    font-size: 15px;
    min-width: 9px;
}

/* Coupé, pas désactivé : à 0.26 le glyphe s'effaçait au point de ressembler à
   un contrôle hors service. Assez éteint pour se distinguer du blanc, assez
   présent pour rester lisible. */
.glyph.off {
    color: alpha(#f5f5f7, 0.45);
}

.value {
    font-family: "JetBrainsMono Nerd Font";
    font-size: 12px;
    color: alpha(#f5f5f7, 0.55);
    /* Assez pour « 100% » à cette taille : la police est monospacée, quatre
       chasses de ~7px. Trop juste, le libellé se recentre à chaque dizaine
       franchie et le chiffre danse pendant qu'on fait glisser la jauge. */
    min-width: 34px;
}

/* Jauges fines : 4px de rail, poignée pleine.
 *
 * Les sélecteurs reprennent la hiérarchie complète de nœuds employée par
 * Adwaita (scale > trough > slider). Écrits plus court (`scale slider`), ils
 * sont moins spécifiques que ceux du thème et se font écraser : la poignée
 * garde alors son anneau clair à centre sombre. */
scale {
    min-height: 10px;
    /* C'est le padding hérité du thème — et non min-height — qui imposait
       44px de haut à chaque jauge : sans cette remise à zéro, le panneau
       fait le double de la hauteur nécessaire. */
    padding: 0;
    margin: 0;
}

scale > trough {
    background-color: alpha(#f5f5f7, 0.14);
    background-image: none;
    border: none;
    box-shadow: none;
    border-radius: 100px;
    min-height: 4px;
}

scale > trough > highlight {
    background-color: #f5f5f7;
    background-image: none;
    border: none;
    box-shadow: none;
    border-radius: 100px;
    min-height: 4px;
}

scale > trough > slider {
    background-color: #f5f5f7;
    background-image: none;
    border: none;
    box-shadow: none;
    border-radius: 100px;
    min-width: 11px;
    min-height: 11px;
    margin: -5px;
}

scale > trough > slider:hover {
    background-color: #ffffff;
}

/* Jauge de l'OSD : sans poignée. Elle rend compte d'une valeur, elle ne se
   règle pas — une poignée y promettrait une interaction qui n'existe pas. */
scale.readonly > trough > slider {
    background-color: transparent;
    min-width: 0;
    min-height: 0;
    margin: 0;
}

button.icon,
button.icon:focus,
button.icon:active {
    background: none;
    background-color: transparent;
    background-image: none;
    border: none;
    outline: none;
    box-shadow: none;
    /* min-width explicite, sinon Adwaita impose le sien : mesuré, le bouton
       faisait 50px de large pour un glyphe de 8. C'était lui la pastille de
       survol démesurée, et lui qui rendait sans effet tout réglage de largeur
       posé sur le label qu'il contient. */
    padding: 0;
    min-width: 10px;
    /* La hauteur réelle vient de la ligne de texte du glyphe (~17px à 13px de
       fonte), pas d'ici : min-height ne sert que de plancher. C'est valign qui
       empêche le bouton de s'étirer sur toute la hauteur de la ligne. */
    min-height: 16px;
}

button.icon.hot {
    background-color: alpha(#f5f5f7, 0.11);
    border-radius: 5px;
}

/* --- Sélecteur de périphériques ------------------------------------- */

button.chevron,
button.chevron:focus,
button.chevron:active {
    background: none;
    background-image: none;
    border: none;
    outline: none;
    box-shadow: none;
    /* Le chevron vit désormais au bout de sa ligne, à la place du pourcentage :
       il ne coûte plus aucune hauteur, seulement quelques pixels de largeur. */
    padding: 0 1px;
    min-width: 14px;
    min-height: 16px;
}

button.chevron.hot {
    background-color: alpha(#f5f5f7, 0.08);
    border-radius: 6px;
}

.chevron-glyph {
    font-family: "JetBrainsMono Nerd Font";
    font-size: 11px;
    color: alpha(#f5f5f7, 0.40);
}

button.device,
button.device:focus,
button.device:active {
    background: none;
    background-image: none;
    border: none;
    outline: none;
    box-shadow: none;
    padding: 0 4px;
    /* 21px et non 19 : la hauteur de ligne suit la taille du texte, passée de
       10 à 12px. Laissée à 19, la ligne serrait les jambages des noms de
       périphériques (« g », « p ») contre son bord. */
    min-height: 21px;
}

button.device.hot {
    background-color: alpha(#f5f5f7, 0.11);
    border-radius: 6px;
}

/* Le périphérique courant se signale par un point, pas par un aplat de
   couleur : la liste doit rester lisible quelle que soit la palette. */
.device-dot {
    font-family: "JetBrainsMono Nerd Font";
    font-size: 11px;
    color: #f5f5f7;
    min-width: 10px;
}

.device-name {
    font-family: "JetBrainsMono Nerd Font";
    font-size: 12px;
    color: alpha(#f5f5f7, 0.62);
}

.device-name.current {
    color: #f5f5f7;
}

/* Glyphes de droite d'une ligne réseau (cadenas, signal) : même taille et
   même gris que le nom, blanc quand la ligne est le réseau en usage.
   min-width : le cadenas garde sa place même absent, pour que les barres
   de signal forment une colonne. */
.net-glyph {
    font-family: "JetBrainsMono Nerd Font";
    font-size: 12px;
    color: alpha(#f5f5f7, 0.62);
    min-width: 12px;
}

.net-glyph.current {
    color: #f5f5f7;
}

/* Champ de mot de passe, glissé sous la ligne du réseau cliqué. Même
   hauteur qu'une ligne, retrait de 18px comme les notes (au niveau du nom),
   fond à peine plus clair que le panneau : c'est une ligne qui s'ouvre,
   pas une boîte de dialogue. Toute la décoration Adwaita est retirée, comme
   pour les boutons. */
entry.secret {
    min-height: 21px;
    padding: 0 6px;
    margin: 2px 4px 2px 18px;
    border: none;
    outline: none;
    box-shadow: none;
    border-radius: 6px;
    background-image: none;
    background-color: alpha(#f5f5f7, 0.10);
    color: #f5f5f7;
    caret-color: #f5f5f7;
    font-family: "JetBrainsMono Nerd Font";
    font-size: 12px;
}

entry.secret:focus-within {
    background-color: alpha(#f5f5f7, 0.16);
}

entry.secret > text > placeholder {
    color: alpha(#f5f5f7, 0.40);
}

/* Les « − » et « + » du réglage des heures empruntent la boîte du chevron
   (button.chevron) mais pas sa couleur : à 40 % d'opacité un chevron se lit
   comme un ornement, ce qui convient à un dépliage et pas à un bouton qu'on
   vise et reclique. */
.step-glyph {
    font-family: "JetBrainsMono Nerd Font";
    font-size: 12px;
    color: alpha(#f5f5f7, 0.75);
}

/* --- Interrupteur de la planification -------------------------------
 *
 * Adwaita dessine le sien en 48x26 : trois fois la hauteur d'une ligne du
 * tiroir. Tout est donc redéfini, et dans le même langage que les jauges —
 * rail sombre au repos, rempli de blanc une fois armé. */
switch.mini {
    min-width: 26px;
    min-height: 14px;
    padding: 0;
    margin: 0;
    border: none;
    outline: none;
    box-shadow: none;
    border-radius: 100px;
    background-image: none;
    background-color: alpha(#f5f5f7, 0.16);
}

switch.mini:checked {
    background-color: #f5f5f7;
}

switch.mini > slider {
    min-width: 10px;
    min-height: 10px;
    margin: 2px;
    border: none;
    box-shadow: none;
    border-radius: 100px;
    background-image: none;
    /* Éteint : pastille grise sur rail sombre. Armé : pastille sombre sur rail
       blanc — c'est le contraste qui bascule, pas seulement la couleur. */
    background-color: alpha(#f5f5f7, 0.55);
}

switch.mini:checked > slider {
    background-color: @background;
}

/* Survol par la classe `hot` et non `:hover`, comme les autres contrôles : le
   pseudo-état de GTK survit au masquage de la fenêtre, et le panneau étant un
   démon, l'interrupteur garderait sa surbrillance d'une ouverture à l'autre. */
switch.mini.hot {
    background-color: alpha(#f5f5f7, 0.26);
}

switch.mini:checked.hot {
    background-color: #ffffff;
}
"""


def run(*args: str, timeout: float = 2) -> str:
    """Lance une commande et renvoie sa sortie (vide si elle échoue).

    Le délai est réglable parce qu'il ne protège pas partout de la même chose :
    `wpctl` répond ou échoue, tandis que `bluetoothctl` attend indéfiniment un
    service arrêté — et ce délai devient alors la durée pendant laquelle le
    panneau ne peut rien afficher."""
    try:
        return subprocess.run(
            args, capture_output=True, text=True, timeout=timeout
        ).stdout.strip()
    except (subprocess.SubprocessError, OSError):
        return ""


def run_async(args: list[str], done=None) -> None:
    """Lance une commande sans bloquer la boucle GTK.

    `run()` convient tant qu'une commande répond en quelques dizaines de
    millisecondes. Ce n'est pas le cas de `bluetoothctl connect` ou `pair`, qui
    négocient avec un appareil distant et prennent plusieurs secondes : le
    panneau resterait figé pendant tout ce temps — plus d'animation, plus de
    survol, et la fermeture automatique elle-même mise en attente.

    `done` reçoit un booléen de réussite, et s'exécute dans la boucle GTK :
    il peut toucher les widgets sans précaution particulière."""
    try:
        proc = Gio.Subprocess.new(
            args,
            Gio.SubprocessFlags.STDOUT_SILENCE | Gio.SubprocessFlags.STDERR_SILENCE,
        )
    except GLib.Error:
        if done is not None:
            done(False)
        return

    def on_finished(process, result) -> None:
        try:
            ok = process.wait_check_finish(result)
        except GLib.Error:
            # Code de retour non nul : appairage refusé, appareil hors de
            # portée. Ce n'est pas une anomalie, c'est une réponse.
            ok = False
        if done is not None:
            done(ok)

    proc.wait_check_async(None, on_finished)


def backlight_device() -> str:
    """Premier périphérique de rétroéclairage exposé par le noyau."""
    try:
        return sorted(p.name for p in Path("/sys/class/backlight").iterdir())[0]
    except (OSError, IndexError):
        return ""


# Une ligne de périphérique dans `wpctl status` :
#   │  *   58. Ryzen HD Audio Controller Stéréo analogique [vol: 0.45 MUTED]
# L'astérisque marque le périphérique par défaut. Le nom court jusqu'au bloc
# [vol: ...], qu'on écarte — le niveau est déjà donné par la jauge au-dessus.
_DEVICE_RE = re.compile(r"(?P<default>\*)?\s*(?P<id>\d+)\.\s+(?P<name>.*?)\s*\[vol:")


def list_devices(section: str) -> list[tuple[int, str, bool]]:
    """Périphériques d'une section de `wpctl status` : (id, nom, par défaut).

    `section` vaut "Sinks" (sorties) ou "Sources" (entrées).

    On analyse la sortie texte plutôt que d'interroger PipeWire directement :
    wpctl est déjà utilisé partout ailleurs dans ce script, et ajouter une
    dépendance à pw-cli ou au module Python de PipeWire pour lister deux
    lignes serait disproportionné."""
    devices: list[tuple[int, str, bool]] = []
    in_audio = False
    inside = False

    for line in run("wpctl", "status").splitlines():
        # Les en-têtes de premier niveau — Audio, Video, Settings — commencent
        # en colonne zéro. Il faut s'y limiter : la section Video possède elle
        # aussi des « Sinks: », et ses caméras se seraient retrouvées dans la
        # liste des sorties audio.
        if line and not line[0].isspace():
            in_audio = line.strip() == "Audio"
            inside = False
            continue
        if not in_audio:
            continue

        # Les caractères de filet servent l'affichage, pas la structure.
        text = line.strip(" │├└─\t")
        if text.endswith(":"):
            inside = text[:-1] == section
            continue
        if not inside:
            continue
        match = _DEVICE_RE.match(text)
        if match:
            devices.append(
                (
                    int(match["id"]),
                    match["name"],
                    match["default"] is not None,
                )
            )
    return devices


# ── Sources de données ────────────────────────────────────────────────
# Chaque contrôle expose la même interface : get() -> (valeur %, éteint),
# set(v) et toggle(). Le widget de jauge ne connaît que ça.


class AudioControl:
    def __init__(self, target: str, icons: list[str], off_icon: str):
        self.target, self.icons, self.off_icon = target, icons, off_icon
        # Dernier état lu. Une lecture ratée doit rendre celui-ci plutôt qu'un
        # état neutre : renvoyer « 0, non coupé » faisait chuter la jauge et
        # changer le glyphe le temps d'un cycle, pour une simple commande qui
        # n'a pas répondu à temps.
        self.last: tuple[int, bool] = (0, False)

    def get(self) -> tuple[int, bool]:
        out = run("wpctl", "get-volume", self.target)
        if not out:
            return self.last
        try:
            # format : "Volume: 0.65" (suivi de " [MUTED]" si coupé)
            self.last = (round(float(out.split()[1]) * 100), "MUTED" in out)
        except (IndexError, ValueError):
            return self.last
        return self.last

    def set(self, value: int) -> None:
        run("wpctl", "set-volume", self.target, f"{value}%")

    def toggle(self) -> None:
        run("wpctl", "set-mute", self.target, "toggle")


class BacklightControl:
    """Luminosité de l'écran via brightnessctl."""

    def __init__(self):
        # Premier périphérique exposé par le noyau (amdgpu_bl1 sur ce laptop) :
        # jamais codé en dur, il change d'une machine à l'autre de la flotte.
        self.device = backlight_device()
        self.icons = [ICON_SUN] * 3
        self.off_icon = ICON_SUN
        self.last: tuple[int, bool] = (0, False)

    def get(self) -> tuple[int, bool]:
        # -m : sortie machine « nom,classe,valeur,pourcentage,max »
        out = run("brightnessctl", "-m", "-d", self.device, "info")
        try:
            self.last = (int(out.split(",")[3].rstrip("%")), False)
        except (IndexError, ValueError):
            # Même parti pris que pour l'audio : garder le dernier état connu
            # plutôt que de faire tomber la jauge à zéro.
            return self.last
        return self.last

    def set(self, value: int) -> None:
        # Jamais 0 : un écran totalement éteint donne l'impression d'un plantage.
        run("brightnessctl", "-d", self.device, "set", f"{max(value, 1)}%")

    def toggle(self) -> None:
        pass  # rien à couper pour la luminosité


# ── Filtre lumière bleue ──────────────────────────────────────────────


def minutes_to_text(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def in_window(now: int, start: int, end: int) -> bool:
    """L'instant `now` tombe-t-il dans la plage [start, end[ ?

    Toutes les valeurs sont des minutes depuis minuit. La plage traverse
    minuit dans le cas courant (21:00 → 07:00) : la comparaison naïve
    `start <= now < end` serait fausse toute la nuit, précisément quand le
    filtre doit être allumé."""
    if start == end:
        return False
    if start < end:
        return start <= now < end
    return now >= start or now < end


class SunsetControl:
    """Filtre lumière bleue via hyprsunset, piloté par `hyprctl hyprsunset`.

    L'état vit ici et non dans le démon : `hyprctl hyprsunset temperature`
    renvoie la dernière température posée même après un `identity`, il ne sait
    donc pas distinguer « coupé » de « appliqué »."""

    DEFAULTS = {
        "level": 0,          # position actuelle de la jauge (0 = filtre coupé)
        "strength": 60,      # intensité que la planification applique
        "scheduled": False,
        "start": 21 * 60,
        "end": 7 * 60,
    }

    def __init__(self):
        self.icons = [ICON_MOON] * 3
        self.off_icon = ICON_MOON
        self.state = dict(self.DEFAULTS)
        self.load()
        self._available = False
        self._probed_at = 0.0
        self.probe()

    # -- Persistance ------------------------------------------------------

    def load(self) -> None:
        try:
            stored = json.loads(SUNSET_STATE.read_text())
        except (OSError, ValueError):
            return
        # Clé par clé : un fichier écrit par une version antérieure ne doit pas
        # faire disparaître un réglage que celle-ci connaît.
        for key, default in self.DEFAULTS.items():
            value = stored.get(key, default)
            if isinstance(default, bool):
                self.state[key] = bool(value)
            elif isinstance(value, int):
                self.state[key] = value

    def save(self) -> None:
        try:
            SUNSET_STATE.parent.mkdir(parents=True, exist_ok=True)
            SUNSET_STATE.write_text(json.dumps(self.state))
        except OSError:
            pass  # un réglage non conservé ne justifie pas de casser le panneau

    # -- Disponibilité ----------------------------------------------------

    def probe(self) -> bool:
        """hyprsunset répond-il ? Résultat mis en cache quelques secondes.

        Sans lui la ligne doit rester inerte plutôt que de disparaître : une
        machine de la flotte sans le paquet garde un panneau utilisable."""
        now = time.monotonic()
        if self._available and now - self._probed_at < 10:
            return True
        self._probed_at = now
        self._available = run(
            "hyprctl", "hyprsunset", "temperature", timeout=0.8
        ).strip().isdigit()
        return self._available

    @property
    def available(self) -> bool:
        return self._available

    # -- Protocole de SliderRow -------------------------------------------

    def get(self) -> tuple[int, bool]:
        level = self.state["level"]
        return level, level == 0

    def set(self, value: int) -> None:
        self.state["level"] = value
        # Une intensité nulle est une extinction, pas un choix d'intensité :
        # on garde la dernière valeur utile pour que la planification ait
        # toujours quelque chose à appliquer le soir venu.
        if value > 0:
            self.state["strength"] = value
        self.save()
        self.apply(value)

    def toggle(self) -> None:
        pass  # la jauge à zéro *est* l'extinction

    # -- Application ------------------------------------------------------

    def apply(self, level: int) -> None:
        if not self.probe():
            return
        if level <= 0:
            run("hyprctl", "hyprsunset", "identity", timeout=1)
            return
        span = SUNSET_NEUTRAL_K - SUNSET_WARMEST_K
        kelvin = SUNSET_NEUTRAL_K - round(span * level / 100)
        run("hyprctl", "hyprsunset", "temperature", str(kelvin), timeout=1)

    # -- Planification ----------------------------------------------------

    def set_scheduled(self, armed: bool) -> None:
        self.state["scheduled"] = armed
        self.save()

    def shift(self, key: str, delta: int) -> None:
        self.state[key] = (self.state[key] + delta) % (24 * 60)
        self.save()


def make_pointer_only(button: Gtk.Button) -> None:
    """Rend un bouton insensible au focus clavier.

    Ces boutons ne se manœuvrent qu'à la souris : Échap ferme le panneau, rien
    ne se parcourt au clavier. Or GTK donne le focus au premier bouton venu à
    l'ouverture, et Adwaita le peint — d'où une pastille grise sur une icône que
    personne n'a survolée."""
    button.set_can_focus(False)
    button.set_focus_on_click(False)


def track_hover(widget: Gtk.Widget) -> None:
    """Reflète le survol dans une classe CSS `hot` plutôt que via `:hover`.

    Le pseudo-état `:hover` de GTK survit au masquage de la fenêtre : le
    panneau étant un démon, un bouton survolé lors d'une ouverture gardait sa
    pastille grise à toutes les suivantes, curseur à l'autre bout de l'écran.
    Une classe que nous posons nous-mêmes peut, elle, être remise à zéro à
    chaque affichage."""
    motion = Gtk.EventControllerMotion()
    motion.connect("enter", lambda *_: widget.add_css_class("hot"))
    motion.connect("leave", lambda *_: widget.remove_css_class("hot"))
    widget.add_controller(motion)


def clear_hover(widget: Gtk.Widget) -> None:
    widget.remove_css_class("hot")


# ── Lignes de liste partagées ─────────────────────────────────────────


def device_row(name: str, marked: bool, on_click) -> Gtk.Button:
    """Une ligne de périphérique : point de marquage, nom, cliquable.

    Partagée par le sélecteur audio et le panneau bluetooth. Les deux listes
    disent la même chose — un choix parmi des appareils, dont l'un est actif —
    et doivent donc se ressembler au pixel près."""
    dot = Gtk.Label(label=ICON_DOT if marked else "")
    dot.add_css_class("device-dot")

    label = Gtk.Label(label=name, xalign=0.0)
    label.add_css_class("device-name")
    if marked:
        label.add_css_class("current")
    # Troncature au milieu, pas à la fin : les noms PipeWire partagent
    # souvent le même début — le contrôleur — et ne se distinguent qu'à la
    # fin (« Stéréo analogique » contre « HDMI »). Couper la fin masquerait
    # précisément l'information utile.
    label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
    label.set_hexpand(True)

    content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
    content.append(dot)
    content.append(label)

    button = Gtk.Button(child=content)
    button.add_css_class("flat")
    button.add_css_class("device")
    button.connect("clicked", lambda _b: on_click())
    make_pointer_only(button)
    track_hover(button)
    return button


def note_row(text: str) -> Gtk.Label:
    """Ligne d'information discrète : liste vide, service absent.

    Seule entorse à la règle « aucun libellé superflu » : un panneau qui
    n'affiche rien se lit comme un panneau cassé, et on ne saurait pas s'il
    n'y a aucun appareil ou si c'est le panneau qui ne répond pas."""
    label = Gtk.Label(label=text, xalign=0.0)
    label.add_css_class("device-name")
    # 18px = les 4px de marge de `button.device`, les 10px du point et les 4px
    # qui l'en séparent. Sans ce retrait, la note démarre en porte-à-faux par
    # rapport aux lignes de périphérique qu'elle remplace.
    label.set_margin_start(18)
    label.set_size_request(-1, 21)
    return label


def clear_children(box: Gtk.Box) -> None:
    while (child := box.get_first_child()) is not None:
        box.remove(child)


# ── Widget de jauge ───────────────────────────────────────────────────


class SliderRow(Gtk.Box):
    """Une ligne : icône (cliquable si le contrôle le permet) + jauge + valeur."""

    def __init__(
        self,
        control,
        mutable: bool = True,
        interactive: bool = True,
        show_value: bool = True,
        trailing: Gtk.Widget | None = None,
    ):
        # 12px de respiration : une fois la colonne du glyphe ramenée de 50 à
        # 10px, c'est elle qui gagnait la place, pas l'espacement. À 8px le
        # glyphe touchait presque le rail — la jauge est raccourcie d'autant,
        # ce qui ne lui coûte rien et rend la colonne d'icônes lisible.
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self.control = control
        self._syncing = False

        self.icon = Gtk.Label()
        self.icon.add_css_class("glyph")

        # L'OSD n'est pas un contrôle : il rend compte. Sans focus clavier ni
        # pointeur, une jauge cliquable y serait un leurre.
        mutable = mutable and interactive

        if mutable:
            widget = Gtk.Button(child=self.icon)
            # "flat" : sans elle, Adwaita repose sa pastille grise sur le bouton.
            widget.add_css_class("flat")
            widget.add_css_class("icon")
            # Centré verticalement, sinon le bouton s'étire sur toute la hauteur
            # de la ligne : min-height n'est alors jamais la contrainte, et la
            # pastille de survol se dessine en capsule allongée.
            widget.set_valign(Gtk.Align.CENTER)
            widget.connect("clicked", self.on_toggle)
            make_pointer_only(widget)
            track_hover(widget)
        else:
            widget = self.icon

        self.button = widget if mutable else None

        self.scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
        self.scale.set_draw_value(False)
        self.scale.set_hexpand(True)
        if interactive:
            self.scale.connect("value-changed", self.on_slide)
        else:
            self.scale.set_can_target(False)
            self.scale.add_css_class("readonly")

        self.value = Gtk.Label(xalign=1.0)
        self.value.add_css_class("value")

        # État de l'animation de la jauge.
        self._anim_tick = 0
        self._anim_from = 0.0
        self._anim_to = 0.0
        self._anim_start = 0
        self._inhibit_timer = 0

        self.append(widget)
        self.append(self.scale)
        # Le pourcentage n'est gardé que pour l'OSD, où il est l'information
        # elle-même. Dans un panneau, la position de la jauge le dit déjà et le
        # chiffre n'ajoute que du bruit.
        if show_value:
            self.append(self.value)
        if trailing is not None:
            self.append(trailing)
        # Hauteur de ligne imposée : laissée libre, GTK réserve la place de la
        # poignée au-dessus et en dessous du rail et double la hauteur utile.
        self.set_size_request(-1, 22)
        self.refresh()

    def refresh(self) -> None:
        """Recharge l'état réel sans redéclencher les callbacks."""
        val, off = self.control.get()

        if off:
            self.icon.set_text(self.control.off_icon)
            self.icon.add_css_class("off")
        else:
            idx = 0 if val < 34 else (1 if val < 67 else 2)
            self.icon.set_text(self.control.icons[idx])
            self.icon.remove_css_class("off")

        # L'icône reflète immédiatement l'état ; seule la jauge glisse.
        self.animate_to(val)

    # -- Animation de la jauge -------------------------------------------

    def set_scale(self, value: float) -> None:
        """Positionne la jauge et son libellé sans déclencher on_slide."""
        self._syncing = True
        self.scale.set_value(value)
        self._syncing = False
        self.value.set_text(f"{round(value)}%")

    def animate_to(self, target: float) -> None:
        current = self.scale.get_value()

        # Saut négligeable ou geste en cours : on pose la valeur directement.
        if self._inhibit_timer or abs(target - current) < 1:
            self.stop_animation()
            self.set_scale(target)
            return

        self._anim_from = current
        self._anim_to = target
        self._anim_start = GLib.get_monotonic_time()
        if not self._anim_tick:
            # Minuterie plutôt qu'add_tick_callback : ce dernier dépend de
            # l'horloge de trame du widget, qui ne tourne pas tant que la
            # surface n'est pas à l'écran. L'OSD étant masqué entre deux
            # appuis, l'animation resterait figée en chemin.
            self._anim_tick = GLib.timeout_add(ANIM_FRAME_MS, self.on_tick)

    def on_tick(self) -> bool:
        progress = min(
            1.0, (GLib.get_monotonic_time() - self._anim_start) / (ANIM_MS * 1000)
        )
        # Cubique sortante : départ franc, arrivée amortie. Une interpolation
        # linéaire paraît molle au début et brutale à l'arrivée.
        eased = 1 - (1 - progress) ** 3
        self.set_scale(self._anim_from + (self._anim_to - self._anim_from) * eased)

        if progress >= 1.0:
            self._anim_tick = 0
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def stop_animation(self) -> None:
        if self._anim_tick:
            GLib.source_remove(self._anim_tick)
            self._anim_tick = 0

    def inhibit_animation(self) -> None:
        """Coupe l'animation le temps d'un geste à la souris."""
        if self._inhibit_timer:
            GLib.source_remove(self._inhibit_timer)
        self._inhibit_timer = GLib.timeout_add(ANIM_INHIBIT_MS, self.release_inhibit)

    def release_inhibit(self) -> bool:
        self._inhibit_timer = 0
        return GLib.SOURCE_REMOVE

    # -- Interaction ------------------------------------------------------

    def on_slide(self, scale: Gtk.Scale) -> None:
        if self._syncing:
            return
        # Le geste fait autorité : on suspend l'animation pour que la
        # resynchronisation périodique ne vienne pas tirer la poignée en arrière.
        self.inhibit_animation()
        val = int(scale.get_value())
        self.control.set(val)
        self.value.set_text(f"{val}%")

    def on_toggle(self, _button: Gtk.Button) -> None:
        self.control.toggle()
        self.refresh()


# ── Ligne audio : jauge + périphériques ───────────────────────────────


class AudioRow(Gtk.Box):
    """Une jauge audio et, dépliable sous elle, la liste des périphériques
    de son type.

    Un sélecteur par ligne plutôt qu'un seul en bas du panneau : le lien entre
    la jauge et la liste qu'elle commande devient immédiat, et le chevron
    occupe la place laissée libre par le pourcentage — donc zéro hauteur en
    plus au repos."""

    def __init__(self, target: str, icons: list[str], off_icon: str,
                 section: str, on_change):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.section = section
        self.on_change = on_change

        self.glyph = Gtk.Label(label=ICON_CHEVRON_DOWN)
        self.glyph.add_css_class("chevron-glyph")

        self.toggle = Gtk.Button(child=self.glyph)
        self.toggle.add_css_class("flat")
        self.toggle.add_css_class("chevron")
        self.toggle.connect("clicked", self.on_toggle)
        make_pointer_only(self.toggle)
        track_hover(self.toggle)

        self.slider = SliderRow(
            AudioControl(target, icons, off_icon),
            show_value=False,
            trailing=self.toggle,
        )

        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)

        self.revealer = Gtk.Revealer(child=self.list)
        self.revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        self.revealer.set_transition_duration(ANIM_MS)

        self.append(self.slider)
        self.append(self.revealer)

    def refresh(self) -> None:
        self.slider.refresh()

    # -- Dépliage ---------------------------------------------------------

    def on_toggle(self, _button: Gtk.Button) -> None:
        self.set_expanded(not self.revealer.get_reveal_child())

    def set_expanded(self, expanded: bool) -> None:
        if expanded:
            # Reconstruit à chaque ouverture : brancher un casque ajoute une
            # sortie, la débrancher la retire. Une liste mise en cache serait
            # fausse au moment précis où on en a besoin.
            self.rebuild()
        self.revealer.set_reveal_child(expanded)
        self.glyph.set_text(ICON_CHEVRON_UP if expanded else ICON_CHEVRON_DOWN)

    def rebuild(self) -> None:
        clear_children(self.list)
        for device_id, name, is_default in list_devices(self.section):
            self.list.append(
                device_row(name, is_default, lambda i=device_id: self.select(i))
            )

    def select(self, device_id: int) -> None:
        run("wpctl", "set-default", str(device_id))
        self.rebuild()
        # La jauge vise @DEFAULT_AUDIO_SINK@ : elle suit le nouveau
        # périphérique, mais il faut relire son niveau, qui lui est propre.
        self.on_change()


# ── Ligne du filtre : jauge + planification ───────────────────────────


class SunsetRow(Gtk.Box):
    """La jauge du filtre lumière bleue et, dépliable sous elle, son horaire.

    Même montage que `AudioRow` : `SliderRow` accepte un widget en fin de ligne,
    et le chevron s'y loge sans coûter de hauteur. La jauge du bas plus le
    chevron occupent alors exactement la largeur de la jauge du haut — les deux
    lignes se terminent au même endroit, sans qu'aucune largeur soit calculée :
    c'est la boîte horizontale qui le donne."""

    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.control = SunsetControl()

        self.glyph = Gtk.Label(label=ICON_CHEVRON_DOWN)
        self.glyph.add_css_class("chevron-glyph")
        # Poussé à droite dans sa boîte. Les deux lignes s'alignent déjà par
        # construction — la boîte horizontale s'en charge — mais un glyphe ne
        # remplit pas la sienne : centré, son encre s'arrêtait visiblement avant
        # le bout du rail du dessus, et c'est l'encre que l'œil compare.
        self.glyph.set_xalign(1.0)

        self.toggle = Gtk.Button(child=self.glyph)
        self.toggle.add_css_class("flat")
        self.toggle.add_css_class("chevron")
        self.toggle.connect("clicked", self.on_toggle)
        make_pointer_only(self.toggle)
        track_hover(self.toggle)

        # Glyphe non cliquable : contrairement au son, il n'y a pas d'état
        # « coupé » à retrouver — la jauge à zéro *est* l'extinction.
        self.slider = SliderRow(
            self.control, mutable=False, show_value=False, trailing=self.toggle
        )

        # Les libellés d'heure sont mis à jour en place : un stepper qu'on
        # reclique ne doit pas perdre sa pastille de survol sous le curseur.
        self.start_label = Gtk.Label()
        self.end_label = Gtk.Label()

        drawer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        drawer.append(self.schedule_row())
        drawer.append(self.time_row("début", "start", self.start_label))
        drawer.append(self.time_row("fin", "end", self.end_label))

        self.revealer = Gtk.Revealer(child=drawer)
        self.revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        self.revealer.set_transition_duration(ANIM_MS)

        self.append(self.slider)
        self.append(self.revealer)

        self.update_times()

    # -- Construction du tiroir -------------------------------------------

    def schedule_row(self) -> Gtk.Box:
        """« [—o] Planifié » : un interrupteur, pas une ligne à cliquer.

        Le point des listes de périphériques dit « c'est celui-ci qui est
        actif » parmi plusieurs ; ici il n'y a rien à choisir, seulement quelque
        chose à armer. Un interrupteur montre les deux positions et sa cible est
        franche, là où une ligne entière cliquable n'annonce pas qu'elle l'est."""
        self.switch = Gtk.Switch()
        self.switch.set_active(self.control.state["scheduled"])
        self.switch.set_valign(Gtk.Align.CENTER)
        self.switch.add_css_class("mini")
        self.switch.set_can_focus(False)
        self.switch.set_focus_on_click(False)
        track_hover(self.switch)
        self.switch.connect("notify::active", self.on_schedule_toggle)

        self.sched_label = Gtk.Label(label="Planifié", xalign=0.0)
        self.sched_label.add_css_class("device-name")
        self.sched_label.set_hexpand(True)
        self.mark_label()

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.append(self.switch)
        row.append(self.sched_label)
        # Respiration au-dessus du tiroir, qui s'ouvre sinon au ras de la jauge.
        row.set_margin_top(3)
        # Même hauteur imposée que les lignes d'heure, et pour la même raison :
        # laissée libre, la ligne prend celle de l'interrupteur (16px), qui est
        # inférieure à celle du texte — les hampes du « P » et l'accent du « é »
        # étaient alors rognés. La marge ne réglait rien, c'est une question de
        # hauteur et non de position.
        row.set_size_request(-1, 21)
        return row

    def mark_label(self) -> None:
        """Le libellé passe au blanc franc quand la planification est armée.

        `.device-name.current` dit déjà « celui-ci est actif » dans les listes de
        périphériques : l'interrupteur montre la position, la couleur confirme
        l'état sans qu'on ait à interpréter un rail."""
        if self.control.state["scheduled"]:
            self.sched_label.add_css_class("current")
        else:
            self.sched_label.remove_css_class("current")

    def time_row(self, title: str, key: str, label: Gtk.Label) -> Gtk.Box:
        """« début  −  21:00  + » : réglage à la souris seule.

        Aucune saisie clavier ici, et ce n'est pas un oubli : le panneau se
        ferme dès que la souris en sort, un champ de texte y serait un piège."""
        name = Gtk.Label(label=title, xalign=0.0)
        name.add_css_class("device-name")
        # Aligné sur le texte « Planifié », soit la largeur de l'interrupteur
        # plus l'espacement de sa ligne. Les heures dépendent de la
        # planification : les décaler moins que leur propre titre inverserait la
        # hiérarchie qu'on lit dans le tiroir.
        name.set_margin_start(SUNSET_SWITCH_W + 8)
        name.set_hexpand(True)

        label.add_css_class("value")
        label.set_xalign(0.5)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        row.append(name)
        row.append(self.step_button("−", key, -SUNSET_STEP_MIN))
        row.append(label)
        row.append(self.step_button("+", key, SUNSET_STEP_MIN))
        row.set_size_request(-1, 21)
        return row

    def step_button(self, text: str, key: str, delta: int) -> Gtk.Button:
        glyph = Gtk.Label(label=text)
        glyph.add_css_class("step-glyph")

        button = Gtk.Button(child=glyph)
        button.add_css_class("flat")
        button.add_css_class("chevron")
        button.connect("clicked", lambda _b: self.on_shift(key, delta))
        make_pointer_only(button)
        track_hover(button)
        return button

    def update_times(self) -> None:
        self.start_label.set_text(minutes_to_text(self.control.state["start"]))
        self.end_label.set_text(minutes_to_text(self.control.state["end"]))

    # -- Interaction -------------------------------------------------------

    def on_schedule_toggle(self, switch: Gtk.Switch, _pspec) -> None:
        self.control.set_scheduled(switch.get_active())
        self.mark_label()

    def on_shift(self, key: str, delta: int) -> None:
        self.control.shift(key, delta)
        self.update_times()

    def on_toggle(self, _button: Gtk.Button) -> None:
        self.set_expanded(not self.revealer.get_reveal_child())

    def set_expanded(self, expanded: bool) -> None:
        if expanded:
            # L'état a pu changer sans passer par l'interrupteur : la
            # planification s'applique aussi quand le panneau est fermé.
            self.switch.set_active(self.control.state["scheduled"])
            self.mark_label()
            self.update_times()
        self.revealer.set_reveal_child(expanded)
        self.glyph.set_text(ICON_CHEVRON_UP if expanded else ICON_CHEVRON_DOWN)

    def refresh(self) -> None:
        self.slider.refresh()
        # hyprsunset absent ou muet : la ligne devient inerte plutôt que de
        # disparaître, et le reste du panneau continue de fonctionner.
        live = self.control.probe()
        self.slider.scale.set_can_target(live)
        self.toggle.set_visible(live)
        if live:
            self.slider.scale.remove_css_class("readonly")
        else:
            self.slider.scale.add_css_class("readonly")
            self.slider.icon.add_css_class("off")


# ── Panneau bluetooth ─────────────────────────────────────────────────

# Une ligne de `bluetoothctl devices` :
#   Device AA:BB:CC:DD:EE:FF Casque Sony WH-1000XM4
_BT_RE = re.compile(r"^Device\s+(?P<mac>[0-9A-Fa-f:]{17})\s+(?P<name>.+)$")


def bt_devices(*filters: str) -> dict[str, str]:
    """Adresse → nom, pour `bluetoothctl devices [Paired|Connected]`.

    Deux appels filtrés plutôt qu'un `bluetoothctl info` par appareil : le coût
    reste constant quel que soit le nombre d'appareils appairés, et l'état
    connecté se déduit d'une différence d'ensembles."""
    devices: dict[str, str] = {}
    for line in run("bluetoothctl", "devices", *filters, timeout=BT_TIMEOUT).splitlines():
        match = _BT_RE.match(line.strip())
        if match:
            devices[match["mac"]] = match["name"]
    return devices


def bt_powered() -> bool | None:
    """État du contrôleur, ou None si le service bluetooth ne répond pas.

    `bluetoothd` arrêté, `bluetoothctl` ne renvoie pas d'erreur : il attend,
    indéfiniment. C'est le `timeout` de `run()` qui le coupe, et la chaîne vide
    qui en résulte est notre seul signal — d'où ce troisième état. Sans lui, un
    service arrêté serait indiscernable d'un contrôleur sans appareil, et le
    panneau afficherait « aucun appareil » pour un bluetooth qui ne tourne
    même pas."""
    out = run("bluetoothctl", "show", timeout=BT_TIMEOUT)
    if not out:
        return None
    return "Powered: yes" in out


class BluetoothPanel(Gtk.Box):
    """Alimentation, appareils appairés, et recherche dépliable.

    Même charpente que `AudioRow` — une ligne de tête dont le glyphe commande
    l'état et dont le chevron déplie une liste — à une différence près : ici
    les appairés sont le sujet du panneau, pas un accessoire d'une jauge. Ils
    restent donc visibles, et c'est la recherche qui se replie."""

    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        # Adresses dont une action est en cours. La ligne correspondante est
        # rendue insensible : connecter demande plusieurs secondes, et sans ça
        # rien n'indiquerait qu'il se passe quelque chose — on recliquerait.
        self.busy: set[str] = set()
        self.scan_proc: subprocess.Popen | None = None
        self.scan_timer = 0
        # Dernier état affiché. La resynchronisation périodique ne reconstruit
        # les lignes que s'il a changé : reconstruire chaque seconde ferait
        # perdre le survol en cours et clignoter la liste sous le curseur.
        self.shown: tuple | None = None
        self.shown_found: tuple | None = None

        self.icon = Gtk.Label(label=ICON_BT)
        self.icon.add_css_class("glyph")
        self.power = Gtk.Button(child=self.icon)
        self.power.add_css_class("flat")
        self.power.add_css_class("icon")
        self.power.set_valign(Gtk.Align.CENTER)
        self.power.connect("clicked", self.on_power)
        make_pointer_only(self.power)
        track_hover(self.power)

        self.chevron_glyph = Gtk.Label(label=ICON_CHEVRON_DOWN)
        self.chevron_glyph.add_css_class("chevron-glyph")
        self.chevron = Gtk.Button(child=self.chevron_glyph)
        self.chevron.add_css_class("flat")
        self.chevron.add_css_class("chevron")
        self.chevron.set_valign(Gtk.Align.CENTER)
        self.chevron.connect("clicked", self.on_scan_toggle)
        make_pointer_only(self.chevron)
        track_hover(self.chevron)

        # Ligne de tête : glyphe à gauche, chevron à droite, rien entre les
        # deux. Même hauteur que les lignes de jauge des autres panneaux, pour
        # que les trois surfaces se ressemblent une fois ouvertes.
        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        gap = Gtk.Box()
        gap.set_hexpand(True)
        head.append(self.power)
        head.append(gap)
        head.append(self.chevron)
        head.set_size_request(-1, 22)

        self.paired_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.found_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)

        # La liste des trouvés défile au-delà de quelques lignes : dans un lieu
        # fréquenté, une dizaine d'appareils nommés étireraient le panneau sur
        # la moitié de l'écran. La hauteur naturelle est conservée tant qu'on
        # reste sous le plafond, donc rien ne change dans le cas courant.
        scroller = Gtk.ScrolledWindow(child=self.found_list)
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_propagate_natural_height(True)
        scroller.set_max_content_height(BT_FOUND_MAX_H)

        self.revealer = Gtk.Revealer(child=scroller)
        self.revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        self.revealer.set_transition_duration(ANIM_MS)

        self.append(head)
        self.append(self.paired_list)
        self.append(self.revealer)

        # Rempli dès la construction, c'est-à-dire au démarrage de session dans
        # le démon : le panneau n'est jamais présenté vide, quitte à montrer un
        # état d'une seconde plus tôt que la resynchronisation corrige aussitôt.
        self.refresh()

    # -- État -------------------------------------------------------------

    def read_state(self) -> tuple:
        """Instantané comparable de ce qui doit être affiché.

        Contrôleur éteint ou absent, on n'interroge pas les appareils : la
        réponse ne servirait pas, et chaque appel est un processus de plus."""
        powered = bt_powered()
        if not powered:
            return (powered, ())
        connected = bt_devices("Connected")
        paired = bt_devices("Paired")
        return (
            powered,
            tuple((mac, name, mac in connected) for mac, name in paired.items()),
        )

    def refresh(self) -> None:
        state = self.read_state()
        if state != self.shown:
            self.shown = state
            self.rebuild(state)

    def rebuild(self, state: tuple) -> None:
        powered, devices = state
        clear_children(self.paired_list)

        if powered is None:
            self.set_icon(ICON_BT_OFF, off=True)
            self.chevron.set_visible(False)
            self.paired_list.append(note_row("service bluetooth arrêté"))
            return

        self.chevron.set_visible(bool(powered))
        if not powered:
            self.set_icon(ICON_BT_OFF, off=True)
            self.paired_list.append(note_row("bluetooth éteint"))
            return

        self.set_icon(
            ICON_BT_ON if any(c for _, _, c in devices) else ICON_BT, off=False
        )
        if not devices:
            self.paired_list.append(note_row("aucun appareil appairé"))
            return
        for mac, name, connected in devices:
            row = device_row(
                name, connected, lambda m=mac, c=connected: self.on_device(m, c)
            )
            row.set_sensitive(mac not in self.busy)
            self.paired_list.append(row)

    def set_icon(self, glyph: str, off: bool) -> None:
        self.icon.set_text(glyph)
        if off:
            self.icon.add_css_class("off")
        else:
            self.icon.remove_css_class("off")

    # -- Actions ----------------------------------------------------------

    def on_power(self, _button: Gtk.Button) -> None:
        powered = self.shown[0] if self.shown else None
        if powered is None:
            return                      # service arrêté : rien à commander
        run_async(
            ["bluetoothctl", "power", "off" if powered else "on"],
            done=lambda _ok: self.invalidate(),
        )

    def on_device(self, mac: str, connected: bool) -> None:
        self.busy.add(mac)
        if self.shown is not None:
            self.rebuild(self.shown)
        run_async(
            ["bluetoothctl", "disconnect" if connected else "connect", mac],
            done=lambda _ok: self.release(mac),
        )

    def on_pair(self, mac: str) -> None:
        self.busy.add(mac)
        # Reconstruction forcée : la liste n'a pas changé, seule la ligne
        # visée devient insensible le temps de l'appairage.
        self.shown_found = None
        self.rebuild_found(self.read_found())

        # `trust` et `connect` ne sont tentés qu'une fois l'appairage réussi :
        # les enchaîner à l'aveugle laisserait derrière un appareil marqué « de
        # confiance » qu'on n'a jamais réussi à appairer.
        def on_connected(_ok) -> None:
            self.release(mac)

        def on_trusted(_ok) -> None:
            run_async(["bluetoothctl", "connect", mac], done=on_connected)

        def on_paired(ok) -> None:
            if not ok:
                self.release(mac)
                return
            run_async(["bluetoothctl", "trust", mac], done=on_trusted)

        run_async(["bluetoothctl", "pair", mac], done=on_paired)

    def release(self, mac: str) -> None:
        self.busy.discard(mac)
        self.invalidate()

    def invalidate(self) -> None:
        """Force la prochaine lecture à reconstruire, état identique ou non."""
        self.shown = None
        self.shown_found = None
        self.refresh()
        if self.scan_timer:
            self.rebuild_found(self.read_found())

    # -- Recherche --------------------------------------------------------

    def on_scan_toggle(self, _button: Gtk.Button) -> None:
        self.set_expanded(not self.revealer.get_reveal_child())

    def set_expanded(self, expanded: bool) -> None:
        """Déplie la recherche. Appelé aussi à la fermeture du panneau, pour
        qu'un scan oublié ne survive pas à la surface qui l'a lancé."""
        self.stop_scan()
        if expanded:
            self.start_scan()
        self.revealer.set_reveal_child(expanded)
        self.chevron_glyph.set_text(
            ICON_CHEVRON_UP if expanded else ICON_CHEVRON_DOWN
        )

    def start_scan(self) -> None:
        try:
            # Popen et non run() : la commande vit BT_SCAN_SECONDS, l'attendre
            # bloquerait le panneau pendant toute la découverte.
            self.scan_proc = subprocess.Popen(
                ["bluetoothctl", "--timeout", str(BT_SCAN_SECONDS), "scan", "on"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            self.scan_proc = None
        self.shown_found = None
        self.rebuild_found(self.read_found())
        self.scan_timer = GLib.timeout_add(BT_SCAN_POLL_MS, self.on_scan_tick)

    def on_scan_tick(self) -> bool:
        # Le processus s'arrête seul au bout de BT_SCAN_SECONDS. On cesse alors
        # de sonder, mais la liste trouvée reste à l'écran : elle vient d'être
        # remplie, l'effacer au moment où on la lit serait absurde.
        finished = self.scan_proc is None or self.scan_proc.poll() is not None
        if finished:
            self.scan_proc = None
            self.scan_timer = 0
        self.rebuild_found(self.read_found())
        return GLib.SOURCE_REMOVE if finished else GLib.SOURCE_CONTINUE

    def stop_scan(self) -> None:
        if self.scan_timer:
            GLib.source_remove(self.scan_timer)
            self.scan_timer = 0
        if self.scan_proc is not None:
            self.scan_proc.terminate()
            self.scan_proc = None

    def read_found(self) -> tuple:
        """Appareils connus mais pas encore appairés — les candidats.

        Les anonymes sont écartés. Un scan en zone habitée ramène surtout des
        balises BLE et des téléphones en adresse aléatoire, dont `bluetoothctl`
        n'a aucun nom à donner : il rend alors l'adresse elle-même, tirets à la
        place des deux-points. Mesuré ici, six appareils trouvés dont cinq de
        cette espèce — six lignes d'hexadécimal pour un seul appareil qu'on
        puisse reconnaître. On ne peut de toute façon pas choisir sciemment
        d'appairer ce qu'on n'est pas capable de nommer."""
        paired = bt_devices("Paired")
        return tuple(
            (mac, name)
            for mac, name in bt_devices().items()
            if mac not in paired and name != mac.replace(":", "-")
        )

    def rebuild_found(self, found: tuple) -> None:
        # L'état de recherche fait partie de la clé, pas seulement la liste :
        # quand le scan s'achève sans rien trouver, la liste reste vide mais la
        # note doit passer de « recherche… » à « aucun appareil trouvé ».
        key = (bool(self.scan_timer), found)
        if key == self.shown_found:
            return
        self.shown_found = key
        clear_children(self.found_list)

        if not found:
            self.found_list.append(
                note_row("recherche…" if self.scan_timer else "aucun appareil trouvé")
            )
            return
        for mac, name in found:
            row = device_row(name, False, lambda m=mac: self.on_pair(m))
            row.set_sensitive(mac not in self.busy)
            self.found_list.append(row)


# ── Panneau wifi (NetworkManager) ─────────────────────────────────────

# En mode terse (`-t`), nmcli sépare les champs par des deux-points et échappe
# ceux qui appartiennent à une valeur (`\:`) — un SSID peut en contenir. On
# coupe donc sur les deux-points nus, puis on retire l'échappement.
_NM_SPLIT_RE = re.compile(r"(?<!\\):")


def nm_fields(line: str) -> list[str]:
    return [field.replace("\\:", ":") for field in _NM_SPLIT_RE.split(line.strip())]


def wifi_radio() -> bool | None:
    """État de la radio, ou None si NetworkManager ne répond pas.

    Même troisième état que `bt_powered()`, pour la même raison : sans lui,
    un service arrêté s'afficherait comme un wifi éteint qu'un clic sur le
    glyphe prétendrait pouvoir rallumer."""
    out = run("nmcli", "-t", "radio", "wifi")
    if out not in ("enabled", "disabled"):
        return None
    return out == "enabled"


def wifi_profiles() -> dict[str, str]:
    """SSID → nom du profil, pour les réseaux enregistrés.

    Le nom d'un profil n'est pas toujours le SSID : NetworkManager suffixe
    (« Iphone_Nicolas 1 ») quand le nom est déjà pris, et c'est le nom qu'il
    faut donner à `con up`. Deux commandes et non une par profil : `con show`
    accepte plusieurs noms d'un coup, le coût reste constant."""
    names = [
        fields[0]
        for fields in map(nm_fields, run("nmcli", "-t", "-f", "NAME,TYPE", "con", "show").splitlines())
        if len(fields) == 2 and fields[1] == "802-11-wireless"
    ]
    if not names:
        return {}
    profiles: dict[str, str] = {}
    name = ""
    for line in run(
        "nmcli", "-t", "-f", "connection.id,802-11-wireless.ssid", "con", "show", *names
    ).splitlines():
        fields = nm_fields(line)
        if len(fields) != 2:
            continue
        if fields[0] == "connection.id":
            name = fields[1]
        elif fields[0] == "802-11-wireless.ssid":
            profiles[fields[1]] = name
    return profiles


def wifi_networks() -> list[tuple[str, int, str, bool]]:
    """Réseaux à portée : (ssid, signal, sécurité, en usage).

    Un même SSID diffusé par plusieurs bornes revient plusieurs fois — mesuré
    ici, « WIFI_ILO » à 64 puis à 59. On ne garde que la plus forte, ou celle
    en usage : la liste parle de réseaux, pas de bornes. Les réseaux sans nom
    (cachés) sont écartés, on ne peut pas cliquer sur du vide.

    `--rescan no` : lire ce que NetworkManager sait déjà, sans le bloquer sur
    une nouvelle recherche. Celle-ci est lancée à part, à l'ouverture."""
    best: dict[str, tuple[str, int, str, bool]] = {}
    for line in run(
        "nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "dev", "wifi", "list", "--rescan", "no"
    ).splitlines():
        fields = nm_fields(line)
        if len(fields) != 4 or not fields[1]:
            continue
        in_use, ssid, signal, security = fields
        entry = (ssid, int(signal or 0), security, in_use == "*")
        prev = best.get(ssid)
        if prev is None or entry[3] or (not prev[3] and entry[1] > prev[1]):
            best[ssid] = entry
    return list(best.values())


def wifi_key_mgmt(security: str) -> str:
    """Gestion de clé à déclarer pour un nouveau profil.

    WPA3 seul impose SAE ; tout le reste (WPA2, WPA1/WPA2, WPA2/WPA3 en mode
    transition) passe par une clé partagée classique."""
    return "sae" if security.strip() == "WPA3" else "wpa-psk"


class WifiPanel(Gtk.Box):
    """Radio, réseaux à portée, connexion en un clic.

    Même charpente que `BluetoothPanel` — glyphe d'alimentation en tête, lignes
    d'appareils dessous — mais une seule liste et pas de chevron : la
    recherche part toute seule à l'ouverture, et les réseaux enregistrés sont
    simplement classés avant les autres. Le cadenas ne marque pas « sécurisé »
    mais « un mot de passe te sera demandé » : un réseau enregistré n'en porte
    pas, puisqu'un clic suffit. Le panneau dit ce que le clic va faire.

    Le mot de passe se saisit dans le panneau, sous la ligne du réseau : pas de
    fenêtre à part. Tant que le champ est là, la surface reste ouverte même si
    le pointeur en sort — on ne tape pas un mot de passe la souris immobile."""

    def __init__(self, on_release):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        # Appelé quand la saisie se referme : c'est l'application qui sait si
        # le pointeur est encore là, et donc s'il faut réarmer la fermeture.
        self.on_release = on_release
        self.busy: set[str] = set()
        self.shown: tuple | None = None
        self.rows_by_ssid: dict[str, Gtk.Button] = {}
        self.entry_ssid: str | None = None
        self.entry_security = ""

        self.icon = Gtk.Label(label=ICON_WIFI_NONE)
        self.icon.add_css_class("glyph")
        self.power = Gtk.Button(child=self.icon)
        self.power.add_css_class("flat")
        self.power.add_css_class("icon")
        self.power.set_valign(Gtk.Align.CENTER)
        self.power.connect("clicked", self.on_power)
        make_pointer_only(self.power)
        track_hover(self.power)

        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        head.append(self.power)
        head.set_size_request(-1, 22)

        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        # Une cinquantaine de réseaux visibles depuis un appartement : la
        # liste défile au-delà de quelques lignes, comme celle du bluetooth.
        # EXTERNAL et non AUTOMATIC : la molette fait défiler, mais aucune
        # barre n'est dessinée. Celle d'Adwaita se pose en surimpression sur
        # le bord droit, c'est-à-dire sur la colonne des glyphes de signal.
        scroller = Gtk.ScrolledWindow(child=self.list)
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.EXTERNAL)
        scroller.set_propagate_natural_height(True)
        scroller.set_max_content_height(WIFI_LIST_MAX_H)

        # Le champ est construit une fois et déplacé sous la ligne cliquée :
        # le recréer à chaque demande perdrait le focus et le texte en cours.
        self.entry = Gtk.PasswordEntry()
        self.entry.add_css_class("secret")
        self.entry.set_property("placeholder-text", "mot de passe")
        self.entry.connect("activate", self.on_entry_activate)
        keys = Gtk.EventControllerKey()
        # Échap sur le champ annule la saisie et s'arrête là. Sans ce
        # contrôleur, la touche remonterait jusqu'à la fenêtre et fermerait
        # tout le panneau au premier appui.
        keys.connect(
            "key-pressed",
            lambda _c, keyval, *_: (self.close_entry(), True)[1]
            if keyval == Gdk.KEY_Escape
            else False,
        )
        self.entry.add_controller(keys)
        self.reveal = Gtk.Revealer(child=self.entry)
        self.reveal.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        self.reveal.set_transition_duration(ANIM_MS)

        self.append(head)
        self.append(scroller)
        self.refresh()

    # -- État -------------------------------------------------------------

    def read_state(self) -> tuple:
        """Instantané comparable : (radio, ((ssid, niveau, sécurité, en usage, profil), …)).

        Le signal est ramené à quatre niveaux — ceux des glyphes — avant la
        comparaison : à un pour cent près il bouge en permanence, et la liste
        se reconstruirait sous le curseur à chaque seconde."""
        radio = wifi_radio()
        if not radio:
            return (radio, ())
        profiles = wifi_profiles()
        networks = [
            (ssid, min(3, signal // 25), security, in_use, profiles.get(ssid))
            for ssid, signal, security, in_use in wifi_networks()
        ]
        # En usage, puis enregistrés, puis les autres — et par signal décroissant
        # à l'intérieur de chaque groupe : ce qu'on est le plus susceptible de
        # vouloir cliquer est en haut.
        networks.sort(key=lambda n: (not n[3], n[4] is None, -n[1], n[0].lower()))
        return (radio, tuple(networks))

    def refresh(self) -> None:
        # Gelé pendant une saisie ou une connexion : reconstruire la liste
        # retirerait le champ sous les doigts, ou dégriserait une ligne dont
        # l'action n'est pas finie.
        if self.entry_ssid is not None or self.busy:
            return
        state = self.read_state()
        if state != self.shown:
            self.shown = state
            self.rebuild(state)

    def rebuild(self, state: tuple) -> None:
        radio, networks = state
        clear_children(self.list)
        self.rows_by_ssid.clear()

        if radio is None:
            self.set_icon(ICON_WIFI_OFF, off=True)
            self.list.append(note_row("NetworkManager arrêté"))
            return
        if not radio:
            self.set_icon(ICON_WIFI_OFF, off=True)
            self.list.append(note_row("wifi éteint"))
            return

        current = next((n for n in networks if n[3]), None)
        self.set_icon(ICON_WIFI[current[1]] if current else ICON_WIFI_NONE, off=False)
        if not networks:
            self.list.append(note_row("aucun réseau à portée"))
            return
        for ssid, level, security, in_use, profile in networks:
            row = self.network_row(ssid, level, security, in_use, profile)
            row.set_sensitive(ssid not in self.busy)
            self.rows_by_ssid[ssid] = row
            self.list.append(row)

    def network_row(self, ssid: str, level: int, security: str, in_use: bool, profile) -> Gtk.Button:
        """Une ligne réseau : point, nom, cadenas éventuel, barres de signal.

        Variante de `device_row()` avec deux glyphes à droite. Le cadenas garde
        sa place même absent, pour que les barres de signal forment une colonne."""
        dot = Gtk.Label(label=ICON_DOT if in_use else "")
        dot.add_css_class("device-dot")

        name = Gtk.Label(label=ssid, xalign=0.0)
        name.add_css_class("device-name")
        name.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        name.set_hexpand(True)

        lock = Gtk.Label(label=ICON_LOCK if security and profile is None else "")
        lock.add_css_class("net-glyph")
        bars = Gtk.Label(label=ICON_WIFI[level])
        bars.add_css_class("net-glyph")
        if in_use:
            for label in (name, lock, bars):
                label.add_css_class("current")

        content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        for widget in (dot, name, lock, bars):
            content.append(widget)

        button = Gtk.Button(child=content)
        button.add_css_class("flat")
        button.add_css_class("device")
        button.connect(
            "clicked", lambda _b: self.on_network(ssid, security, in_use, profile)
        )
        make_pointer_only(button)
        track_hover(button)

        if profile is not None:
            # Clic droit : oublier. Indispensable pour corriger un mot de passe
            # mémorisé de travers — sans ça, chaque clic rejouerait le mauvais.
            forget = Gtk.GestureClick()
            forget.set_button(Gdk.BUTTON_SECONDARY)
            forget.connect("pressed", lambda *_: self.on_forget(ssid, profile))
            button.add_controller(forget)
        return button

    def set_icon(self, glyph: str, off: bool) -> None:
        self.icon.set_text(glyph)
        if off:
            self.icon.add_css_class("off")
        else:
            self.icon.remove_css_class("off")

    # -- Actions ----------------------------------------------------------

    def on_power(self, _button: Gtk.Button) -> None:
        radio = self.shown[0] if self.shown else None
        if radio is None:
            return                      # service arrêté : rien à commander
        run_async(
            ["nmcli", "radio", "wifi", "off" if radio else "on"],
            done=lambda _ok: self.invalidate(),
        )

    def on_network(self, ssid: str, security: str, in_use: bool, profile) -> None:
        if ssid in self.busy:
            return
        if in_use:
            self.start(ssid, ["nmcli", "con", "down", "id", profile or ssid])
        elif profile is not None:
            self.start(ssid, ["nmcli", "-w", str(WIFI_CONNECT_WAIT), "con", "up", "id", profile])
        elif "802.1X" in security:
            # Réseau d'entreprise : identifiant, certificat, méthode EAP… un
            # clic ne peut pas suffire, l'éditeur complet prend le relais.
            run_async(["nm-connection-editor"])
        elif not security:
            self.start(
                ssid, ["nmcli", "-w", str(WIFI_CONNECT_WAIT), "dev", "wifi", "connect", ssid]
            )
        else:
            self.open_entry(ssid, security)

    def on_forget(self, ssid: str, profile: str) -> None:
        self.start(ssid, ["nmcli", "con", "delete", "id", profile])

    def start(self, ssid: str, args: list[str], done=None) -> None:
        """Lance une action sur un réseau, sa ligne grisée jusqu'au résultat."""
        self.busy.add(ssid)
        if self.shown is not None:
            self.rebuild(self.shown)

        def on_done(ok: bool) -> None:
            if done is not None:
                done(ok)
            else:
                self.release(ssid)

        run_async(args, done=on_done)

    def release(self, ssid: str) -> None:
        self.busy.discard(ssid)
        self.invalidate()

    def invalidate(self) -> None:
        """Force la prochaine lecture à reconstruire, état identique ou non."""
        self.shown = None
        self.refresh()

    # -- Mot de passe -----------------------------------------------------

    def open_entry(self, ssid: str, security: str, refused: bool = False) -> None:
        row = self.rows_by_ssid.get(ssid)
        if row is None:
            return                      # le réseau a disparu entre-temps
        if self.entry_ssid is not None:
            self.list.remove(self.reveal)
        self.entry_ssid = ssid
        self.entry_security = security
        self.entry.set_text("")
        self.entry.set_property(
            "placeholder-text", "mot de passe refusé" if refused else "mot de passe"
        )
        # Replié hors de l'arbre — donc sans animation — puis inséré et déplié :
        # c'est ce qui donne le glissement à chaque ouverture, et pas seulement
        # à la première.
        self.reveal.set_reveal_child(False)
        self.list.insert_child_after(self.reveal, row)
        self.reveal.set_reveal_child(True)
        self.entry.grab_focus()

    def close_entry(self, notify: bool = True) -> None:
        if self.entry_ssid is None:
            return
        self.entry_ssid = None
        self.entry.set_text("")
        self.list.remove(self.reveal)
        if notify:
            self.on_release()
        self.invalidate()

    def on_entry_activate(self, _entry) -> None:
        ssid, security = self.entry_ssid, self.entry_security
        secret = self.entry.get_text()
        if ssid is None or not secret:
            return
        # Marqué occupé AVANT de refermer le champ : la reconstruction qui suit
        # doit déjà griser la ligne.
        self.busy.add(ssid)
        self.close_entry()
        if self.shown is not None:
            self.rebuild(self.shown)
        self.connect_new(ssid, security, secret)

    def connect_new(self, ssid: str, security: str, secret: str) -> None:
        """Crée le profil puis l'active, le secret passant par un fichier.

        Jamais sur la ligne de commande : `/proc/<pid>/cmdline` est lisible par
        tout processus de la machine, et `nmcli -w` vit plusieurs secondes.
        Le fichier est créé en 0600 dans XDG_RUNTIME_DIR — tmpfs privé à la
        session — et effacé dès que nmcli a rendu la main.

        À l'échec, le profil est supprimé : nmcli le laisse derrière lui, et
        le réseau réapparaîtrait « enregistré » avec un mauvais secret, chaque
        clic échouant alors en silence. On redemande plutôt le mot de passe."""
        try:
            fd = os.open(WIFI_SECRET, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as handle:
                handle.write(f"802-11-wireless-security.psk:{secret}\n")
        except OSError:
            self.release(ssid)
            return

        def on_up(ok: bool) -> None:
            WIFI_SECRET.unlink(missing_ok=True)
            if ok:
                self.release(ssid)
                return
            run_async(
                ["nmcli", "con", "delete", "id", ssid],
                done=lambda _ok: self.refused(ssid, security),
            )

        def on_added(ok: bool) -> None:
            if not ok:
                WIFI_SECRET.unlink(missing_ok=True)
                self.release(ssid)
                return
            run_async(
                ["nmcli", "-w", str(WIFI_CONNECT_WAIT), "con", "up", "id", ssid,
                 "passwd-file", str(WIFI_SECRET)],
                done=on_up,
            )

        run_async(
            ["nmcli", "con", "add", "type", "wifi", "con-name", ssid, "ssid", ssid,
             "wifi-sec.key-mgmt", wifi_key_mgmt(security)],
            done=on_added,
        )

    def refused(self, ssid: str, security: str) -> None:
        self.release(ssid)
        # Panneau déjà refermé : rien à rouvrir, le réseau se représentera
        # simplement comme inconnu au prochain clic.
        if self.get_mapped():
            self.open_entry(ssid, security, refused=True)

    # -- Crochets de l'application ----------------------------------------

    def keep_open(self) -> bool:
        return self.entry_ssid is not None

    def on_open(self) -> None:
        # Recherche relancée à chaque ouverture, sans attendre son résultat :
        # NetworkManager met sa liste à jour au fil de l'eau et la
        # resynchronisation à la seconde la ramasse. Refusée si la précédente
        # est trop récente — sans conséquence, la liste est alors déjà fraîche.
        run_async(["nmcli", "dev", "wifi", "rescan"])

    def set_expanded(self, expanded: bool) -> None:
        """Appelé à la fermeture du panneau : une saisie ne lui survit pas."""
        if not expanded:
            self.close_entry(notify=False)


# ── Profils d'énergie (power-profiles-daemon) ─────────────────────────

# Ordre d'affichage : du plus sobre au plus gourmand. `powerprofilesctl list`
# les rend dans l'ordre inverse, mais une liste de réglages se lit du moins au
# plus — comme une jauge, dont la gauche est toujours le minimum.
POWER_PROFILES = (
    ("power-saver", "Économie"),
    ("balanced", "Équilibré"),
    ("performance", "Performance"),
)

# Une ligne de profil dans `powerprofilesctl list` : une étoile pour l'actif,
# puis le nom suivi de deux-points en fin de ligne. Les lignes de détail
# (`CpuDriver:  amd_pstate`, `Degraded:  no`) portent une valeur après les
# deux-points, et l'ancre de fin les écarte.
#
# Le motif s'applique à la ligne *débarrassée de son indentation*, et non à la
# ligne brute. `run()` termine par un `.strip()` global, qui rogne l'indentation
# de la première ligne seulement : un motif qui compte sur les deux espaces de
# tête reconnaissait tous les profils sauf celui du haut — `performance` ici,
# absent du panneau sans le moindre message.
_PP_RE = re.compile(r"^(?P<active>\*\s+)?(?P<name>[A-Za-z0-9_-]+):$")


def power_profiles() -> tuple | None:
    """(nom, actif) pour chaque profil offert, ou None si le service ne répond pas.

    Un seul appel plutôt qu'un `list` doublé d'un `get` : la sortie de `list`
    marque déjà l'actif d'une étoile, et chaque appel est un processus de plus
    dans une resynchronisation qui tourne en continu."""
    out = run("powerprofilesctl", "list")
    if not out:
        return None
    found = [
        (m["name"], m["active"] is not None)
        for line in out.splitlines()
        if (m := _PP_RE.match(line.strip()))
    ]
    if not found:
        return None
    # Les profils connus d'abord, dans notre ordre ; les autres à la suite. Un
    # pilote peut en exposer d'autres — les ignorer les rendrait invisibles et
    # impossibles à quitter depuis le panneau.
    known = [name for name, _ in POWER_PROFILES]
    return tuple(
        sorted(found, key=lambda p: known.index(p[0]) if p[0] in known else len(known))
    )


class PowerPanel(Gtk.Box):
    """Les profils d'énergie, un par ligne, point sur celui qui est actif.

    Pas de ligne de tête ni de glyphe : contrairement au bluetooth, il n'y a
    rien à allumer ici — un profil est toujours en vigueur, on ne fait qu'en
    choisir un autre. Le panneau est donc exactement ce qu'il montre, une liste
    de choix, et reprend telle quelle celle du sélecteur audio."""

    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.shown: tuple | None = None
        self.refresh()

    def refresh(self) -> None:
        # `shutil.which` fait partie de la clé : sans lui, un paquet installé en
        # cours de session n'apparaîtrait qu'au prochain changement de profil,
        # c'est-à-dire jamais puisqu'il n'y en a aucun à changer.
        state = (shutil.which("powerprofilesctl") is not None, power_profiles())
        if state != self.shown:
            self.shown = state
            self.rebuild(state)

    def rebuild(self, state: tuple) -> None:
        installed, profiles = state
        clear_children(self)

        if not installed:
            self.append(note_row("power-profiles-daemon absent"))
            return
        if profiles is None:
            self.append(note_row("service d'énergie arrêté"))
            return

        labels = dict(POWER_PROFILES)
        for name, active in profiles:
            self.append(
                device_row(
                    labels.get(name, name), active, lambda n=name: self.on_pick(n)
                )
            )

    def on_pick(self, name: str) -> None:
        run("powerprofilesctl", "set", name)
        self.refresh()


# ── Application ───────────────────────────────────────────────────────


class QuickPanel(Gtk.Application):
    def __init__(self, mode: str, show_at_start: bool):
        super().__init__(application_id=f"dev.arrakis.quickpanel.{mode}")
        self.mode = mode
        self.is_osd = mode == "osd"
        self.show_at_start = show_at_start
        self.close_timer = 0
        self.sync_timer = 0
        self.entered = False
        # Pointeur actuellement sur la surface. `entered` dit s'il y est déjà
        # venu ; celui-ci dit s'il y est encore — c'est ce qu'il faut savoir
        # quand une saisie se referme pour décider si le panneau doit suivre.
        self.inside = False
        self.osd_rows: dict = {}
        self.rows: list = []
        # Filtre lumière bleue : présent seulement en mode luminosité.
        self.sunset: SunsetRow | None = None
        self.sunset_inside: bool | None = None

    def do_activate(self) -> None:
        # hold() : sans ça, GTK quitte dès que la fenêtre est cachée, et le
        # démon mourrait à la première fermeture du panneau.
        self.hold()

        self.win = Gtk.ApplicationWindow(application=self)
        self.win.add_css_class("quick-panel")

        LayerShell.init_for_window(self.win)
        LayerShell.set_layer(self.win, LayerShell.Layer.OVERLAY)
        LayerShell.set_namespace(self.win, f"quick-panel-{self.mode}")

        if self.is_osd:
            # Ancré en bas et sans clavier : l'OSD ne doit jamais prendre le
            # focus, sinon régler le volume interromprait la saisie en cours.
            LayerShell.set_anchor(self.win, LayerShell.Edge.BOTTOM, True)
            LayerShell.set_margin(self.win, LayerShell.Edge.BOTTOM, OSD_MARGIN_BOTTOM)
            LayerShell.set_keyboard_mode(self.win, LayerShell.KeyboardMode.NONE)
        else:
            # Ancré en haut, sous la pastille de waybar. La marge part du bas de
            # la zone exclusive de la barre, pas du haut de l'écran : 8px
            # suffisent à décoller le panneau de la pastille.
            LayerShell.set_anchor(self.win, LayerShell.Edge.TOP, True)
            LayerShell.set_margin(self.win, LayerShell.Edge.TOP, 8)
            LayerShell.set_keyboard_mode(self.win, LayerShell.KeyboardMode.ON_DEMAND)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.add_css_class("panel")
        if self.is_osd:
            box.add_css_class("osd")

        if self.mode == "sound":
            self.rows = [
                AudioRow(SINK, ICON_VOL, ICON_MUTE, "Sinks", self.sync),
                AudioRow(SOURCE, [ICON_MIC] * 3, ICON_MIC_MUTE, "Sources", self.sync),
            ]
            width = 280
        elif self.mode == "bluetooth":
            # Même largeur que le panneau son : les deux affichent des noms
            # d'appareils, et deux surfaces de largeurs différentes sous la
            # même pastille se remarquent.
            self.rows = [BluetoothPanel()]
            width = 280
        elif self.mode == "wifi":
            self.rows = [WifiPanel(self.on_row_release)]
            width = 280
        elif self.mode == "power":
            # Trois libellés courts tiendraient dans bien moins, mais les quatre
            # panneaux pendent de la même pastille : une surface plus étroite
            # que ses voisines se remarquerait au passage de l'une à l'autre.
            self.rows = [PowerPanel()]
            width = 280
        elif self.is_osd:
            # Les trois contrôles sont construits d'avance et une seule ligne
            # est visible à la fois : reconstruire le widget à chaque appui
            # ferait clignoter la surface.
            self.osd_rows = {
                "volume": SliderRow(
                    AudioControl(SINK, ICON_VOL, ICON_MUTE), interactive=False
                ),
                "mic": SliderRow(
                    AudioControl(SOURCE, [ICON_MIC] * 3, ICON_MIC_MUTE),
                    interactive=False,
                ),
                "backlight": SliderRow(
                    BacklightControl(), mutable=False, interactive=False
                ),
            }
            self.rows = list(self.osd_rows.values())
            width = OSD_WIDTH
        else:
            # Même parti pris que le panneau son : pas de pourcentage, la
            # position de la jauge suffit.
            self.sunset = SunsetRow()
            self.rows = [
                SliderRow(BacklightControl(), mutable=False, show_value=False),
                self.sunset,
            ]
            # Même largeur que les panneaux son et bluetooth : la ligne du
            # filtre déplie des libellés et deux réglages d'heure, que 200px
            # serraient.
            #
            # 280 et non 240 depuis que le texte est passé à 12px : à largeur
            # constante, la troncature au milieu mangeait les noms de
            # périphériques jusqu'à « Ryzen HD Aud… éo analogique ». Agrandir le
            # texte sans élargir la boîte revenait à échanger une lisibilité
            # contre une autre.
            width = 280

        for row in self.rows:
            box.append(row)

        self.win.set_child(box)
        self.win.set_default_size(width, -1)
        box.set_size_request(width, -1)

        if not self.is_osd:
            # Fermeture automatique dès que la souris quitte le panneau.
            # L'OSD n'en a pas : il n'est pas fait pour être survolé, et son
            # extinction est pilotée par le temps.
            motion = Gtk.EventControllerMotion()
            motion.connect("enter", self.on_enter)
            motion.connect("leave", self.on_leave)
            self.win.add_controller(motion)

            keys = Gtk.EventControllerKey()
            keys.connect(
                "key-pressed",
                lambda _c, keyval, *_: (self.hide_panel(), True)[1]
                if keyval == Gdk.KEY_Escape
                else False,
            )
            self.win.add_controller(keys)

        # SIGUSR1 : signal de bascule envoyé par les appels suivants du script.
        # GLib.unix_signal_add est déprécié au profit de GLibUnix.signal_add,
        # absent des versions plus anciennes : on prend l'un ou l'autre.
        try:
            gi.require_version("GLibUnix", "2.0")
            from gi.repository import GLibUnix

            GLibUnix.signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, self.on_signal)
        except (ValueError, ImportError):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, self.on_signal)

        if self.sunset is not None:
            # La planification tourne dans le démon, pas dans un service à part :
            # ce processus vit déjà toute la session, et l'état est réglé ici.
            # Un premier passage immédiat pour qu'ouvrir la session en pleine
            # plage horaire allume le filtre sans attendre la minute suivante.
            self.on_sunset_tick()
            GLib.timeout_add_seconds(SUNSET_TICK_S, self.on_sunset_tick)

        if self.show_at_start:
            self.show_osd() if self.is_osd else self.show_panel()

    # -- Planification du filtre ------------------------------------------

    def on_sunset_tick(self) -> bool:
        """Applique l'horaire, et seulement aux bascules.

        On n'agit qu'au franchissement d'une borne, jamais à chaque minute :
        sinon un réglage fait à la main serait écrasé dans les soixante
        secondes. Un geste manuel vaut donc jusqu'à la prochaine bascule."""
        control = self.sunset.control
        if not control.state["scheduled"]:
            # Désarmer ne change rien à l'écran : on oublie seulement où on en
            # était, pour que réarmer applique la plage dès le prochain passage.
            self.sunset_inside = None
            return GLib.SOURCE_CONTINUE

        now = time.localtime()
        inside = in_window(
            now.tm_hour * 60 + now.tm_min, control.state["start"], control.state["end"]
        )
        if inside != self.sunset_inside:
            self.sunset_inside = inside
            control.set(control.state["strength"] if inside else 0)
            self.sunset.slider.refresh()
        return GLib.SOURCE_CONTINUE

    # -- Affichage --------------------------------------------------------

    def show_panel(self) -> None:
        # Le survol ne survit pas d'une ouverture à l'autre : au moment où le
        # panneau réapparaît, le pointeur est ailleurs et aucun bouton ne doit
        # porter sa pastille.
        self.clear_all_hover()
        # Présenté d'abord, relu ensuite : les lignes portent déjà le dernier
        # état connu, et faire attendre la surface derrière un sous-processus
        # coûterait ici jusqu'à une seconde — c'est exactement ce qui arrive
        # quand `bluetoothctl` n'a personne pour lui répondre.
        self.win.present()
        for row in self.rows:
            row.refresh()
            on_open = getattr(row, "on_open", None)
            if on_open is not None:
                on_open()
        # Ne resynchroniser que panneau ouvert : inutile de sonder wpctl en
        # permanence pendant que le démon dort.
        if not self.sync_timer:
            self.sync_timer = GLib.timeout_add_seconds(1, self.sync)

        # Le curseur est encore sur la barre : on n'arme la fermeture au survol
        # qu'une fois qu'il est entré au moins une fois dans le panneau, sinon
        # celui-ci se refermerait dans la foulée de son ouverture.
        self.entered = False
        self.cancel_close()
        self.close_timer = GLib.timeout_add(GRAB_DELAY_MS, self.on_close_timeout)

    def show_osd(self) -> None:
        """Affiche le contrôle demandé et réarme l'extinction."""
        control = self.read_request()
        for name, row in self.osd_rows.items():
            visible = name == control
            row.set_visible(visible)
            if visible:
                row.refresh()

        self.win.present()
        self.cancel_close()
        self.close_timer = GLib.timeout_add(OSD_HIDE_MS, self.on_close_timeout)

    def clear_all_hover(self) -> None:
        """Efface la classe `hot` partout dans la fenêtre.

        Un parcours de l'arbre plutôt qu'une énumération des boutons connus :
        la liste devait être complétée à chaque nouveau panneau, et un oubli ne
        se voyait que par une pastille de survol fantôme, plusieurs ouvertures
        plus tard. Retirer une classe absente ne coûte rien."""
        def walk(widget: Gtk.Widget) -> None:
            clear_hover(widget)
            child = widget.get_first_child()
            while child is not None:
                walk(child)
                child = child.get_next_sibling()

        walk(self.win)

    def read_request(self) -> str:
        """Contrôle demandé par le dernier appel client.

        Repli sur le volume : c'est le cas de très loin le plus fréquent, et
        un OSD vide serait plus déroutant qu'un OSD sur le mauvais contrôle."""
        try:
            control = request_path().read_text().strip()
        except OSError:
            return "volume"
        return control if control in self.osd_rows else "volume"

    def hide_panel(self) -> None:
        self.cancel_close()
        if self.sync_timer:
            GLib.source_remove(self.sync_timer)
            self.sync_timer = 0
        # Replié à la fermeture : le panneau doit toujours se rouvrir compact,
        # sinon un dépliage oublié dicte la taille de toutes les ouvertures
        # suivantes. Côté bluetooth, c'est aussi ce qui arrête la recherche —
        # un scan ne doit pas survivre à la surface qui l'a lancé.
        for row in self.rows:
            collapse = getattr(row, "set_expanded", None)
            if collapse is not None:
                collapse(False)
        self.win.set_visible(False)

    def on_signal(self) -> bool:
        if self.is_osd:
            # Jamais une bascule : deux appuis rapprochés doivent prolonger
            # l'affichage, pas l'éteindre au second.
            self.show_osd()
        elif self.win.get_visible():
            self.hide_panel()
        else:
            self.show_panel()
        return GLib.SOURCE_CONTINUE

    def sync(self) -> bool:
        # Les niveaux bougent aussi ailleurs (touches multimédia, autre appli).
        for row in self.rows:
            row.refresh()
        return GLib.SOURCE_CONTINUE

    # -- Survol -----------------------------------------------------------

    def on_enter(self, *_args) -> None:
        self.entered = True
        self.inside = True
        self.cancel_close()

    def on_leave(self, *_args) -> None:
        # Un « leave » avant tout « enter » vient du pointeur qui se trouve
        # ailleurs au moment où la surface apparaît : il ne doit rien fermer.
        self.inside = False
        if not self.entered:
            return
        self.cancel_close()
        self.close_timer = GLib.timeout_add(CLOSE_DELAY_MS, self.on_close_timeout)

    def on_close_timeout(self) -> bool:
        self.close_timer = 0
        # Une saisie en cours retient la surface : on ne tape pas un mot de
        # passe en gardant la souris dessus. La fermeture sera réarmée quand
        # la ligne rendra la main (`on_row_release`).
        if any(getattr(row, "keep_open", lambda: False)() for row in self.rows):
            return GLib.SOURCE_REMOVE
        self.hide_panel()
        return GLib.SOURCE_REMOVE

    def on_row_release(self) -> None:
        """Une ligne a fini de retenir le panneau : pointeur parti, on referme."""
        if not self.inside:
            self.cancel_close()
            self.close_timer = GLib.timeout_add(CLOSE_DELAY_MS, self.on_close_timeout)

    def cancel_close(self) -> None:
        if self.close_timer:
            GLib.source_remove(self.close_timer)
            self.close_timer = 0


def load_css() -> None:
    """Palette pywal + feuille du panneau, dans cet ordre.

    Les @define-color doivent précéder leur usage et ne traversent pas les
    frontières entre providers : on concatène plutôt que d'empiler deux
    providers ou d'utiliser @import.
    """
    try:
        palette = WAL_COLORS.read_text(encoding="utf-8")
    except OSError:
        palette = FALLBACK_COLORS

    provider = Gtk.CssProvider()
    provider.load_from_data((palette + CSS).encode("utf-8"))
    # Priorité au-dessus de USER (800) : GTK charge ~/.config/gtk-4.0/gtk.css à
    # ce niveau-là. En restant sur APPLICATION (600), nos règles de jauge se
    # faisaient écraser et la poignée gardait son anneau clair.
    # (Ce fichier pointait alors vers Graphite-Dark ; il porte aujourd'hui notre
    # propre feuille, mais il est toujours chargé en USER — la règle tient.)
    Gtk.StyleContext.add_provider_for_display(
        Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1
    )


def main() -> int:
    lock = lock_path(_MODE)
    lock.write_text(str(os.getpid()))
    try:
        load_css()
        # --daemon : démarrage de session, on prépare la fenêtre sans l'afficher.
        return QuickPanel(_MODE, show_at_start="--daemon" not in sys.argv).run([])
    finally:
        lock.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
