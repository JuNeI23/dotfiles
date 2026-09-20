#!/usr/bin/env python3
"""Traduit la palette pywal vers les formats que pywal ne sait pas produire.

Appelé par set-wallpaper.sh juste après `wal`. Lit ~/.cache/wal/colors.json et
écrit dans le même dossier :

    colors-gtk.css        consommé par ~/.config/gtk-3.0/gtk.css et gtk-4.0/gtk.css
    colors-qt6ct.conf     schéma de couleurs qt6ct
    colors-hyprlock.conf  variables hyprlang pour l'écran de verrouillage

et met à jour `workbench.colorCustomizations` dans le settings.json de VSCodium,
qui le surveille et se recolore à chaud.

Pourquoi un script plutôt que des templates pywal
-------------------------------------------------
Les templates pywal ne savent que substituer : ils ne peuvent pas *choisir*.
Or l'accent ne peut pas être un indice fixe. Vérifié sur les wallpapers du
dépôt : selon l'image, `color5` sort tantôt en rouge vif (#b92204), tantôt en
gris-bleu terne (#84848a). Un accent gris a déjà été explicitement rejeté.

On classe donc les couleurs par vivacité — saturation x valeur en HSV — et on
prend la plus haute. Les indices 1 à 6 seulement : 0 est le fond, 7 le texte,
et 9 à 14 n'en sont que les variantes claires, souvent identiques.
"""
import colorsys
import json
import sys
from pathlib import Path

CACHE = Path.home() / ".cache" / "wal"
VSCODIUM_SETTINGS = Path.home() / ".config" / "VSCodium" / "User" / "settings.json"

LIGHT_TEXT = "#f5f5f7"
DARK_TEXT = "#12100f"


def rgb(hex_color):
    return tuple(int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5))


def vividness(hex_color):
    _, s, v = colorsys.rgb_to_hsv(*rgb(hex_color))
    return s * v


def text_on(hex_color):
    """Blanc ou quasi-noir selon le fond, plutôt qu'un blanc systématique.

    L'accent est choisi pour sa vivacité, pas pour sa clarté : sur un cuivre
    sablé (#c17c52) le blanc tombe à 3,3:1 alors que le texte sombre donne
    5,7:1. On tranche sur la luminance relative (formule WCAG).

    Le seuil 0,179 n'est pas arbitraire : c'est le point où les deux contrastes
    s'égalisent, sqrt(1,05 x 0,05) - 0,05. Au-dessus, le texte sombre gagne."""
    def channel(c):
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(c) for c in rgb(hex_color))
    luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return DARK_TEXT if luminance > 0.179 else LIGHT_TEXT


def mix(a, b, t):
    """Même rôle que mix() en CSS GTK : a tiré vers b d'une fraction t."""
    ra, rb = rgb(a), rgb(b)
    return "#" + "".join(f"{round((x + (y - x) * t) * 255):02x}" for x, y in zip(ra, rb))


def load():
    data = json.loads((CACHE / "colors.json").read_text())
    colors = data["colors"]
    special = data["special"]
    accent = max((colors[f"color{i}"] for i in range(1, 7)), key=vividness)
    return special, colors, accent


def write_gtk(special, colors, accent, accent_fg, dim):
    (CACHE / "colors-gtk.css").write_text(f"""\
/* Généré par gen-theme.py — ne pas éditer.
 * Le mappage vers les couleurs nommées GTK/libadwaita se fait dans
 * common/gtk-3.0/gtk.css et common/gtk-4.0/gtk.css. */

@define-color wal_bg      {special['background']};
@define-color wal_fg      {special['foreground']};
@define-color wal_accent  {accent};
@define-color wal_accent_fg {accent_fg};
@define-color wal_accent2 {colors['color4']};
@define-color wal_dim     {dim};
""")


def write_qt(special, colors, accent, accent_fg, dim):
    """qt6ct attend 22 couleurs #aarrggbb par état, dans l'ordre des rôles
    QPalette : WindowText, Button, Light, Midlight, Dark, Mid, Text, BrightText,
    ButtonText, Base, Window, Shadow, Highlight, HighlightedText, Link,
    LinkVisited, AlternateBase, NoRole, ToolTipBase, ToolTipText,
    PlaceholderText, Accent."""
    def a(hexv, alpha="ff"):
        return f"#{alpha}{hexv.lstrip('#')}"

    fg, bg = special["foreground"], special["background"]
    c1, c2, c4 = colors["color1"], colors["color2"], colors["color4"]
    on_accent = a(accent_fg)

    def row(text, highlight, placeholder_alpha):
        return ", ".join([
            a(text), a(c1), a(c2), a(c1), a(bg), a(dim), a(text), "#ffffffff",
            a(text), a(bg), a(bg), "#ff000000", a(highlight), on_accent, a(accent),
            a(c4), a(c1), "#ff000000", a(c1), a(text),
            a(text, placeholder_alpha), a(accent),
        ])

    (CACHE / "colors-qt6ct.conf").write_text(f"""\
; Généré par gen-theme.py — ne pas éditer.
[ColorScheme]
active_colors={row(fg, accent, "80")}
inactive_colors={row(fg, c4, "80")}
disabled_colors={row(dim, c2, "66")}
""")


def write_hyprlock(special, colors, accent, accent_fg, dim):
    def rgba(hexv, alpha="ff"):
        return f"rgba({hexv.lstrip('#')}{alpha})"

    (CACHE / "colors-hyprlock.conf").write_text(f"""\
# Généré par gen-theme.py — ne pas éditer.
# Variables hyprlang sourcées par hyprlock.conf, qui définit les mêmes noms
# en repli au cas où ce fichier n'existerait pas encore.

$wal_bg          = {rgba(special['background'])}
$wal_fg          = {rgba(special['foreground'])}
$wal_accent      = {rgba(accent)}
$wal_accent_fg   = {rgba(accent_fg)}
$wal_dim         = {rgba(dim)}
$wal_bg_soft     = {rgba(special['background'], 'b3')}
$wal_accent_soft = {rgba(accent, '66')}
""")


def write_vscodium(special, colors, accent, accent_fg, dim):
    """Recolore l'habillage de VSCodium, pas la coloration syntaxique.

    Une palette pywal est tirée d'une image : cinq rouges sombres sur un
    wallpaper Dune. Ça habille une fenêtre, ça ne distingue pas un mot-clé
    d'une chaîne. Le thème de code reste celui de l'éditeur ; seuls les plans
    (fond, barres, onglets, listes) et l'accent suivent le wallpaper, avec les
    mêmes rapports de mix() que gtk.css.

    Le fichier est réécrit en gardant tout le reste : VS Code accepte les
    commentaires (JSONC) mais nous non — un settings.json commenté est laissé
    intact, avec un message, plutôt qu'écrasé."""
    bg, fg = special["background"], special["foreground"]
    view, header, popover = mix(bg, fg, 0.03), mix(bg, fg, 0.07), mix(bg, fg, 0.09)
    border = mix(bg, fg, 0.16)
    theme = {
        "focusBorder": accent,
        "editor.background": view,
        "editor.foreground": fg,
        "editor.lineHighlightBackground": header,
        "editor.selectionBackground": accent + "66",
        "editorCursor.foreground": fg,
        "editorLineNumber.foreground": dim,
        "editorLineNumber.activeForeground": fg,
        "editorGroup.border": border,
        "editorGroupHeader.tabsBackground": bg,
        "editorWidget.background": popover,
        "tab.activeBackground": view,
        "tab.inactiveBackground": bg,
        "tab.activeForeground": fg,
        "tab.inactiveForeground": dim,
        "tab.border": bg,
        "tab.activeBorderTop": accent,
        "activityBar.background": bg,
        "activityBar.foreground": fg,
        "activityBar.inactiveForeground": dim,
        "activityBar.border": border,
        "activityBarBadge.background": accent,
        "activityBarBadge.foreground": accent_fg,
        "sideBar.background": bg,
        "sideBar.foreground": fg,
        "sideBar.border": border,
        "sideBarSectionHeader.background": bg,
        "list.hoverBackground": header,
        "list.activeSelectionBackground": accent,
        "list.activeSelectionForeground": accent_fg,
        "list.inactiveSelectionBackground": popover,
        "titleBar.activeBackground": bg,
        "titleBar.activeForeground": fg,
        "titleBar.inactiveBackground": bg,
        "titleBar.inactiveForeground": dim,
        "titleBar.border": border,
        "statusBar.background": bg,
        "statusBar.foreground": fg,
        "statusBar.noFolderBackground": bg,
        "statusBar.border": border,
        "statusBarItem.remoteBackground": accent,
        "statusBarItem.remoteForeground": accent_fg,
        "panel.background": bg,
        "panel.border": border,
        "panelTitle.activeBorder": accent,
        "terminal.background": bg,
        "input.background": popover,
        "input.border": border,
        "input.placeholderForeground": dim,
        "dropdown.background": popover,
        "dropdown.border": border,
        "quickInput.background": popover,
        "widget.border": border,
        "button.background": accent,
        "button.foreground": accent_fg,
        "button.hoverBackground": mix(accent, fg, 0.15),
        "badge.background": accent,
        "badge.foreground": accent_fg,
        "progressBar.background": accent,
        "textLink.foreground": accent,
        "scrollbarSlider.background": dim + "66",
    }
    try:
        settings = json.loads(VSCODIUM_SETTINGS.read_text()) if VSCODIUM_SETTINGS.exists() else {}
    except ValueError:
        print("gen-theme: settings.json de VSCodium illisible, laissé tel quel", file=sys.stderr)
        return
    settings["workbench.colorCustomizations"] = theme
    VSCODIUM_SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    VSCODIUM_SETTINGS.write_text(json.dumps(settings, indent=4, ensure_ascii=False) + "\n")


def main():
    try:
        special, colors, accent = load()
    except (OSError, ValueError, KeyError) as err:
        print(f"gen-theme: palette illisible ({err})", file=sys.stderr)
        return 1

    dim = colors["color8"]
    accent_fg = text_on(accent)
    write_gtk(special, colors, accent, accent_fg, dim)
    write_qt(special, colors, accent, accent_fg, dim)
    write_hyprlock(special, colors, accent, accent_fg, dim)
    write_vscodium(special, colors, accent, accent_fg, dim)

    if "--verbose" in sys.argv:
        print(f"accent retenu : {accent} (vivacité {vividness(accent):.2f}), texte {accent_fg}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
