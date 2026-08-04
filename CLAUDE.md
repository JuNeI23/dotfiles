# Dotfiles — Flotte Arch Linux / Hyprland

## Contexte

Ce repo contient la configuration système de toute la flotte (ordinateurs perso + homelab), en cours de migration vers Arch Linux. Direction artistique commune inspirée de Dune : moderne, épurée, finition "Apple-like". Chaque machine est personnalisée à partir d'un wallpaper propre, d'où sont tirés des couleurs automatiquement via pywal ou autre.
**Machine pilote : `arrakis-core`** (laptop principal). C'est la référence de toute la flotte : tout ce qui est validé ici est ensuite dupliqué/adapté sur les autres machines.

## Architecture du repo

```
common/            config partagée par toutes les machines (Hyprland, waybar, rofi, kitty, scripts)
hosts/<machine>/   overrides spécifiques à une machine (couleurs, résolution, wallpaper, monitors)
theme/             wallpapers 
install.sh         bootstrap pour déployer sur une nouvelle machine (symlink common + host)
```

## Stack

Arch Linux, Hyprland (Wayland), waybar, rofi/wofi, terminal zsh, pacman/yay pour les paquets, systemd user services pour l'automatisation.

## Règles de sécurité — IMPORTANT

- Ne jamais exécuter `pacman -S`, `pacman -R*`, `systemctl` (start/stop/restart/enable/disable), ou toute commande modifiant le système en dehors de `$HOME`, sans validation explicite.
- Toujours proposer un plan avant un changement touchant une session Hyprland active (risque de crash du WM en cours d'usage).
- Avant d'éditer un fichier de config critique (`hyprland.conf`, config waybar...), expliquer le changement et pourquoi.
- Les scripts d'installation doivent être idempotents, commentés, et testables sans tout casser.

## Conventions

- Nommage des machines : Ce n'est pas toi qui t'en occupes.
- Commits : conventionnels (`feat`, `fix`, `refactor`, `docs`) + scope (`hypr`, `waybar`, `theme`, `scripts`...).
- Toute nouvelle feature est validée sur `arrakis-core` avant duplication sur le reste de la flotte.
- chaque feature est aussi documentée sur le readme.md

## Objectif actuel

Livrer un workspace Hyprland abouti sur `arrakis-core` (modulaire, sécurisé, ergonomique, intelligent, joli, scalable) comme pilote.
