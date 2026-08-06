#!/usr/bin/env python3
"""Panneaux de réglage rapide et OSD — surfaces Wayland ancrées sur la barre.

    quick-panel.py sound        bascule le panneau son (sortie + entrée)
    quick-panel.py brightness   bascule le panneau luminosité
    quick-panel.py osd <contrôle> <action>
                                applique le changement ET affiche l'OSD
                                contrôle : volume | mic | backlight
                                action   : up | down | mute
    quick-panel.py <mode> --daemon
                                démarre le démon sans afficher le panneau
                                (lancé au démarrage de session)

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


def run(*args: str) -> str:
    """Lance une commande et renvoie sa sortie (vide si elle échoue).

    Défini ici, avant tout import GTK : le chemin client s'en sert pour
    appliquer les changements de volume et de luminosité."""
    try:
        return subprocess.run(
            args, capture_output=True, text=True, timeout=2
        ).stdout.strip()
    except (subprocess.SubprocessError, OSError):
        return ""


SINK = "@DEFAULT_AUDIO_SINK@"
SOURCE = "@DEFAULT_AUDIO_SOURCE@"

# Pas par contrôle, en pourcentage.
#
# La luminosité passe par la courbe perceptuelle de brightnessctl (-e4), qui
# amplifie fortement en haut d'échelle : mesuré sur cette dalle, un pas de 5 %
# faisait chuter de 81 % à 65 %, soit 16 points bruts d'un seul appui. À 2 %,
# la progression devient régulière — 7 points à 81 %, 5 à 60 %, 3 à 30 %,
# 2 à 15 % — et la répétition de touche (bindel) donne une variation continue.
STEPS = {"volume": "5", "mic": "5", "backlight": "2"}

# Contrôles que l'OSD sait afficher, et commandes correspondantes.
OSD_CONTROLS = ("volume", "mic", "backlight")


def request_path() -> Path:
    """Contrôle à afficher au prochain SIGUSR1.

    Un fichier plutôt qu'un second signal : SIGUSR2 suffirait pour deux
    contrôles, pas pour les suivants (micro, verrouillage majuscules)."""
    return RUNTIME / "quick-panel-osd.req"


def backlight_device() -> str:
    try:
        return sorted(p.name for p in Path("/sys/class/backlight").iterdir())[0]
    except (OSError, IndexError):
        return ""


def apply_action(control: str, action: str) -> None:
    """Applique le changement demandé, sans GTK.

    C'est le client qui agit, et non le démon : la touche doit répondre même
    si le démon a été tué, et un aller-retour par signal ajouterait de la
    latence là où on en gagne."""
    step = STEPS.get(control, "5")
    sign = "+" if action == "up" else "-"

    if control == "volume":
        if action == "mute":
            run("wpctl", "set-mute", SINK, "toggle")
        else:
            # -l 1.0 : plafond à 100 %, sinon wpctl laisse monter au-delà et
            # sature. Uniquement à la hausse, la baisse n'a pas besoin de borne.
            limit = ["-l", "1.0"] if action == "up" else []
            run("wpctl", "set-volume", *limit, SINK, f"{step}%{sign}")
    elif control == "mic":
        if action == "mute":
            run("wpctl", "set-mute", SOURCE, "toggle")
        else:
            run("wpctl", "set-volume", SOURCE, f"{step}%{sign}")
    elif control == "backlight":
        device = backlight_device()
        if device:
            # -e4 -n2 : courbe perceptuelle, et jamais en dessous de 2 % — un
            # écran totalement éteint donne l'impression d'un plantage.
            run("brightnessctl", "-e4", "-n2", "-d", device, "set", f"{step}%{sign}")


def parse_args() -> tuple[str, str, str]:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    mode = args[0] if args else "sound"
    control = args[1] if len(args) > 1 else ""
    action = args[2] if len(args) > 2 else ""
    return mode, control, action


_MODE, _CONTROL, _ACTION = parse_args()

_USAGE = (
    f"usage: {Path(sys.argv[0]).name} [sound|brightness] [--daemon]\n"
    f"       {Path(sys.argv[0]).name} osd <volume|mic|backlight> <up|down|mute>"
)

if _MODE not in ("sound", "brightness", "osd"):
    print(_USAGE, file=sys.stderr)
    sys.exit(2)

if _MODE == "osd" and _CONTROL:
    if _CONTROL not in OSD_CONTROLS:
        print(_USAGE, file=sys.stderr)
        sys.exit(2)
    apply_action(_CONTROL, _ACTION)
    # Écrit avant de signaler : le démon lit ce fichier à la réception.
    # Vaut aussi quand aucun démon ne tourne — ce processus va le devenir et
    # affichera le bon contrôle dès son ouverture.
    try:
        request_path().write_text(_CONTROL)
    except OSError:
        pass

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

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gtk, Gdk, GLib, Gtk4LayerShell as LayerShell  # noqa: E402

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
OSD_WIDTH = 210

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
    /* Fond repris du wallpaper via pywal, comme la pastille de waybar. */
    background: alpha(@background, 0.88);
    border: 1px solid alpha(#f5f5f7, 0.10);
    border-radius: 14px;
    padding: 6px 12px;
}

.glyph {
    font-family: "JetBrainsMono Nerd Font";
    font-size: 15px;
    color: #f5f5f7;
    min-width: 20px;
}

.glyph.off {
    color: alpha(#f5f5f7, 0.26);
}

.value {
    font-family: "JetBrainsMono Nerd Font";
    font-size: 10px;
    color: alpha(#f5f5f7, 0.55);
    min-width: 30px;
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
    padding: 0 2px;
    min-height: 18px;
}

button.icon:hover {
    background-color: alpha(#f5f5f7, 0.11);
    border-radius: 8px;
}
"""


# ── Sources de données ────────────────────────────────────────────────
# Chaque contrôle expose la même interface : get() -> (valeur %, éteint),
# set(v) et toggle(). Le widget de jauge ne connaît que ça.


class AudioControl:
    def __init__(self, target: str, icons: list[str], off_icon: str):
        self.target, self.icons, self.off_icon = target, icons, off_icon

    def get(self) -> tuple[int, bool]:
        out = run("wpctl", "get-volume", self.target)
        if not out:
            return 0, False
        try:
            # format : "Volume: 0.65" (suivi de " [MUTED]" si coupé)
            return round(float(out.split()[1]) * 100), "MUTED" in out
        except (IndexError, ValueError):
            return 0, "MUTED" in out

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

    def get(self) -> tuple[int, bool]:
        # -m : sortie machine « nom,classe,valeur,pourcentage,max »
        out = run("brightnessctl", "-m", "-d", self.device, "info")
        try:
            return int(out.split(",")[3].rstrip("%")), False
        except (IndexError, ValueError):
            return 0, False

    def set(self, value: int) -> None:
        # Jamais 0 : un écran totalement éteint donne l'impression d'un plantage.
        run("brightnessctl", "-d", self.device, "set", f"{max(value, 1)}%")

    def toggle(self) -> None:
        pass  # rien à couper pour la luminosité


# ── Widget de jauge ───────────────────────────────────────────────────


class SliderRow(Gtk.Box):
    """Une ligne : icône (cliquable si le contrôle le permet) + jauge + valeur."""

    def __init__(self, control, mutable: bool = True, interactive: bool = True):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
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
            widget.connect("clicked", self.on_toggle)
        else:
            widget = self.icon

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
        self.append(self.value)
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
        self.osd_rows: dict = {}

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

        if self.mode == "sound":
            self.rows = [
                SliderRow(AudioControl(SINK, ICON_VOL, ICON_MUTE)),
                SliderRow(AudioControl(SOURCE, [ICON_MIC] * 3, ICON_MIC_MUTE)),
            ]
            width = 240
            # Emplacement réservé au sélecteur entrée/sortie (pas encore implémenté).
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
            self.rows = [SliderRow(BacklightControl(), mutable=False)]
            width = 200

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

        if self.show_at_start:
            self.show_osd() if self.is_osd else self.show_panel()

    # -- Affichage --------------------------------------------------------

    def show_panel(self) -> None:
        for row in self.rows:
            row.refresh()
        self.win.present()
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
        self.cancel_close()

    def on_leave(self, *_args) -> None:
        # Un « leave » avant tout « enter » vient du pointeur qui se trouve
        # ailleurs au moment où la surface apparaît : il ne doit rien fermer.
        if not self.entered:
            return
        self.cancel_close()
        self.close_timer = GLib.timeout_add(CLOSE_DELAY_MS, self.on_close_timeout)

    def on_close_timeout(self) -> bool:
        self.close_timer = 0
        self.hide_panel()
        return GLib.SOURCE_REMOVE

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
