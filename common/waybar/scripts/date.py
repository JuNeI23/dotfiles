#!/usr/bin/env python3
"""Date formatée pour waybar : « Ma. 4 Août ».

Les noms sont codés en dur plutôt que tirés de la locale : `%a` en fr_FR
renvoie « mar. » et `%B » « août » (minuscule), ce qui ne correspond pas au
format voulu. Ça garantit aussi le même rendu sur toutes les machines de la
flotte, quelle que soit leur locale.

Sortie : JSON attendu par un module `custom/*` de waybar.
"""
import calendar
import json
from datetime import date

JOURS = ["Lu.", "Ma.", "Me.", "Je.", "Ve.", "Sa.", "Di."]
MOIS = [
    "Janvier", "Février", "Mars", "Avril", "Mai", "Juin",
    "Juillet", "Août", "Septembre", "Octobre", "Novembre", "Décembre",
]

today = date.today()
text = f"{JOURS[today.weekday()]} {today.day} {MOIS[today.month - 1]}"

# Calendrier du mois en cours. Construit à la main : calendar.formatmonth()
# sortirait les en-têtes de colonnes en anglais (Mo Tu We...).
header = f"{MOIS[today.month - 1]} {today.year}".center(20)
cols = "Lu Ma Me Je Ve Sa Di"
lines = []
for week in calendar.Calendar(firstweekday=0).monthdayscalendar(today.year, today.month):
    cells = []
    for day in week:
        if day == 0:
            cells.append("  ")
        elif day == today.day:
            cells.append(f"<b>{day:2d}</b>")  # jour courant en gras
        else:
            cells.append(f"{day:2d}")
    lines.append(" ".join(cells))
tooltip = "<tt>" + "\n".join([header, cols] + lines) + "</tt>"

print(json.dumps({"text": text, "tooltip": tooltip}, ensure_ascii=False))
