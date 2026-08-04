#!/usr/bin/env python3
"""Panneaux de réglage rapide — surfaces Wayland ancrées sous la barre.

    quick-panel.py sound        bascule le panneau son (sortie + entrée)
    quick-panel.py brightness   bascule le panneau luminosité
    quick-panel.py <mode> --daemon
                                démarre le démon sans afficher le panneau
                                (lancé au démarrage de session)

Fonctionne en démon : importer GTK coûte ~270 ms, ce qui rendait chaque
ouverture perceptiblement lente. Le premier appel crée le processus et la
fenêtre ; les suivants ne font que lui envoyer SIGUSR1, et l'affichage est
alors immédiat. Le démon est lancé au démarrage de session (startup_apps.conf)
pour que même le premier clic soit instantané.

Le panneau se referme tout seul quand la souris en sort, ou avec Échap.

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


def parse_mode() -> str:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    return args[0] if args else "sound"


_MODE = parse_mode()
if _MODE not in ("sound", "brightness"):
    print(
        f"usage: {Path(sys.argv[0]).name} [sound|brightness] [--daemon]",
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

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gtk, Gdk, GLib, Gtk4LayerShell as LayerShell  # noqa: E402

SINK = "@DEFAULT_AUDIO_SINK@"
SOURCE = "@DEFAULT_AUDIO_SOURCE@"
WAL_COLORS = Path.home() / ".cache/wal/colors-waybar.css"

# Délai de grâce avant fermeture quand la souris sort : traverser le panneau
# en diagonale ou passer d'une jauge à l'autre ne doit pas le faire disparaître.
CLOSE_DELAY_MS = 350

# À l'ouverture, le curseur est encore sur l'icône de la barre, pas sur le
# panneau : on laisse ce délai pour l'y amener. Passé ce temps sans survol,
# le panneau se referme seul.
GRAB_DELAY_MS = 2500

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


def run(*args: str) -> str:
    """Lance une commande et renvoie sa sortie (vide si elle échoue)."""
    try:
        return subprocess.run(
            args, capture_output=True, text=True, timeout=2
        ).stdout.strip()
    except (subprocess.SubprocessError, OSError):
        return ""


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
        # codé en dur, il changerait sur une autre machine de la flotte.
        devices = sorted(p.name for p in Path("/sys/class/backlight").iterdir())
        self.device = devices[0] if devices else ""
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

    def __init__(self, control, mutable: bool = True):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.control = control
        self._syncing = False

        self.icon = Gtk.Label()
        self.icon.add_css_class("glyph")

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
        self.scale.connect("value-changed", self.on_slide)

        self.value = Gtk.Label(xalign=1.0)
        self.value.add_css_class("value")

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
        self._syncing = True
        self.scale.set_value(val)
        self._syncing = False

        if off:
            self.icon.set_text(self.control.off_icon)
            self.icon.add_css_class("off")
        else:
            idx = 0 if val < 34 else (1 if val < 67 else 2)
            self.icon.set_text(self.control.icons[idx])
            self.icon.remove_css_class("off")

        self.value.set_text(f"{val}%")

    def on_slide(self, scale: Gtk.Scale) -> None:
        if self._syncing:
            return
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
        self.show_at_start = show_at_start
        self.close_timer = 0
        self.sync_timer = 0
        self.entered = False

    def do_activate(self) -> None:
        # hold() : sans ça, GTK quitte dès que la fenêtre est cachée, et le
        # démon mourrait à la première fermeture du panneau.
        self.hold()

        self.win = Gtk.ApplicationWindow(application=self)
        self.win.add_css_class("quick-panel")

        # Surface layer-shell ancrée en haut, sous la pastille de waybar.
        LayerShell.init_for_window(self.win)
        LayerShell.set_layer(self.win, LayerShell.Layer.OVERLAY)
        LayerShell.set_anchor(self.win, LayerShell.Edge.TOP, True)
        # La marge part du bas de la zone exclusive de waybar, pas du haut de
        # l'écran : 8px suffisent pour décoller le panneau de la pastille.
        LayerShell.set_margin(self.win, LayerShell.Edge.TOP, 8)
        LayerShell.set_namespace(self.win, f"quick-panel-{self.mode}")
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
        else:
            self.rows = [SliderRow(BacklightControl(), mutable=False)]
            width = 200

        for row in self.rows:
            box.append(row)

        self.win.set_child(box)
        self.win.set_default_size(width, -1)
        box.set_size_request(width, -1)

        # Fermeture automatique dès que la souris quitte le panneau.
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
            self.show_panel()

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

    def hide_panel(self) -> None:
        self.cancel_close()
        if self.sync_timer:
            GLib.source_remove(self.sync_timer)
            self.sync_timer = 0
        self.win.set_visible(False)

    def on_signal(self) -> bool:
        if self.win.get_visible():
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
    # Priorité au-dessus de USER (800) : ~/.config/gtk-4.0/gtk.css est un lien
    # vers le thème Graphite-Dark, que GTK charge à ce niveau-là. En restant sur
    # APPLICATION (600), toutes nos règles de jauge se faisaient écraser par le
    # thème et la poignée gardait son anneau.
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
