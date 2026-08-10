# Dotfiles — flotte Arch Linux / Hyprland

Configuration système de la flotte, en cours de migration vers Arch Linux.
Direction artistique commune inspirée de Dune : moderne, épurée, finition
« Apple-like ». Chaque machine dérive ses couleurs de son propre wallpaper.

**Machine pilote : `arrakis-core`** — tout est validé ici avant d'être dupliqué.

## Structure

```
common/            config identique sur toute la flotte
  hypr/            Hyprland, hypridle, hyprlock, scripts
  waybar/          barre + panneaux
  rofi/            launcher et powermenu (uniquement ceux utilisés)
  kitty/  wal/  swaync/  gtk-3.0/  qt6ct/  zsh/
hosts/<machine>/   ce qui ne peut pas être partagé
  hypr/monitors.conf
theme/wallpapers/  source unique des images
install.sh         déploie le repo par liens symboliques
```

Le découpage est volontairement asymétrique : **le seul réglage réellement
propre à une machine est la définition des écrans**. Tout le reste est commun,
parce que les couleurs ne sont pas figées dans les fichiers — elles sont
dérivées du wallpaper à l'exécution.

## Installation sur une machine

```bash
git clone <repo> ~/dotfiles
cd ~/dotfiles
./install.sh                 # simulation : affiche ce qui serait fait
./install.sh --apply         # exécute
```

Le script :

- **n'installe jamais un paquet** — il vérifie les binaires requis et affiche la
  commande `pacman` à lancer soi-même ;
- **déplace tout fichier existant** dans `~/.dotfiles-backup/<horodatage>/`
  avant de le remplacer, jamais d'écrasement silencieux ;
- **est idempotent** : la seconde exécution ne signale plus aucun changement.
  C'est le test qui prouve que le système reflète exactement le repo.

Ajouter une machine = créer `hosts/<hostname>/hypr/monitors.conf`, puis lancer
le script. Il résout `hosts/$(cat /etc/hostname)` tout seul ; `--host <nom>`
permet de forcer.

## Features livrées

### Wallpaper & palette (`set-wallpaper.sh`)

Point d'entrée unique du thème : changer de fond d'écran change toute la palette.

| Commande | Effet |
|---|---|
| `set-wallpaper.sh` | sélecteur rofi avec miniatures (bind `SUPER+W`) |
| `set-wallpaper.sh <image>` | applique cette image |
| `set-wallpaper.sh --restore` | réapplique le dernier choix (lancé au démarrage de session) |

Chaîne : **awww** pose le fond avec transition → **pywal16** extrait la palette →
**`gen-theme.py`** en dérive les formats que pywal ne sait pas produire →
Hyprland, waybar, swaync et les applications GTK sont rechargés à chaud ; kitty et
rofi relisent seuls leurs imports `~/.cache/wal/`. Le choix est persisté dans
`~/.cache/current_wallpaper`.

Trois points à connaître :

- Le daemon s'appelle **`awww-daemon`**, pas `swww-daemon`. `swww` a été renommé en
  `awww` fin 2025 ; le paquet Arch `awww` *remplace* `swww` et les anciens noms de
  binaires n'existent plus, seules les options CLI sont inchangées.
- Le backend pywal est forcé sur **`colorthief`** (surchargeable via `WAL_BACKEND`).
  Le défaut de pywal (`wal`, basé sur imagemagick) plante en `IndexError` sur les
  images à faible variété chromatique, dont le wallpaper par défaut.
- Les applications Qt ne relisent leur palette qu'au démarrage : une fenêtre déjà
  ouverte gardera ses anciennes couleurs.

### Theming GTK / Qt / hyprlock (`gen-theme.py`)

Les templates pywal ne savent que substituer, jamais choisir. Or **l'accent ne
peut pas être un indice fixe de la palette** : selon le wallpaper, `color5` sort
tantôt en rouge vif (`#b92204`), tantôt en gris-bleu terne (`#84848a`).
`gen-theme.py` classe donc les couleurs 1 à 6 par vivacité (saturation × valeur)
et retient la plus haute. Il calcule aussi la couleur du texte posé sur l'accent
— quasi-noir ou blanc selon la luminance, seuil WCAG à 0,179 — parce qu'un blanc
systématique tombait à 3,3:1 de contraste sur les teintes sableuses.

Il écrit trois fichiers dans `~/.cache/wal/` : `colors-gtk.css`,
`colors-qt6ct.conf` et `colors-hyprlock.conf`.

**Graphite-Dark n'est plus utilisé pour GTK.** Le thème code ses couleurs en dur
dans ses règles au lieu de les dériver des couleurs nommées de libadwaita :
redéfinir `accent_bg_color` se chargeait sans la moindre erreur et ne peignait
rien. Sur la base libadwaita nue, ces mêmes noms pilotent réellement le rendu.
Le compromis est assumé : on renonce au style Graphite pour que les applications
suivent vraiment le fond d'écran. Le retour en arrière est documenté en tête de
`common/gtk-4.0/gtk.css`.

En GTK3 il n'y a pas de libadwaita, et `@define-color` ne franchit pas les
frontières de fournisseur CSS : redéfinir un nom dans la feuille utilisateur
n'atteint pas les règles d'Adwaita. `common/gtk-3.0/gtk.css` écrit donc des
règles explicites, limitées aux endroits où la couleur se voit — fond,
sélection, accent, champs de saisie.

Deux réglages qui ne sont pas des fichiers, donc non versionnables :

- `color-scheme = prefer-dark` dans dconf. **C'est lui, et non `gtk-theme-name`,
  qui déclenche le mode sombre de libadwaita en GTK4.** `install.sh` le vérifie
  et affiche la commande sans l'exécuter.
- `qt6ct.conf` contient le seul chemin absolu du repo (`color_scheme_path`) :
  qt6ct n'expand ni `~` ni les variables. À adapter si le nom d'utilisateur
  change d'une machine à l'autre.

### Barre et panneaux de réglage

Une pastille unique centrée : date, heure, puis réseau, bluetooth, luminosité,
son, batterie, notifications, tray. Pas de workspaces, pas de titre de fenêtre,
pas de pourcentages — le détail vit dans les panneaux.

`SUPER+B` (`toggle-waybar.sh`) fait disparaître la barre pour rendre la hauteur
aux fenêtres. Le script **tue** waybar au lieu de la masquer : `SIGUSR1` la rend
bien invisible, mais son layer conserve sa zone exclusive — `hyprctl layers`
affiche toujours `1280x30` après le signal — donc les fenêtres ne récupèrent
rien, et c'était tout l'objet du raccourci.

Le bind pointe le script par **chemin absolu**, comme tous les autres. Hyprland
exécute ses `exec` avec le PATH de la session, qui ne contient pas
`~/.local/bin` : celui-ci n'est ajouté que par `.zshrc`, que le compositeur ne
lit jamais. Un bind vers un simple nom de commande installé là marche tant qu'on
le teste depuis un terminal et échoue silencieusement au clavier.

`quick-panel.py` fournit les panneaux son, luminosité, bluetooth et énergie, plus
l'OSD des touches multimédia — un seul script, cinq modes (GTK4 + layer-shell).
Ils tournent en démon dès le login et sont réveillés par `SIGUSR1`, ce qui ramène
l'ouverture de ~500 ms à ~70 ms. Ils se referment seuls quand la souris en sort ;
`notif-panel.sh` applique le même comportement au centre swaync, qui n'expose
aucune option native pour ça.

Dans le panneau son, **chaque jauge porte son propre chevron**, au bout de sa
ligne : celui de la sortie déplie les sorties, celui de l'entrée déplie les
entrées. Un sélecteur unique en bas du panneau obligeait à faire le lien
mentalement entre une liste et la jauge qu'elle commande ; là, le rapport est
immédiat. Le chevron occupe la place laissée libre par le pourcentage, donc il
ne coûte aucune hauteur : **58 px replié** — moins que les 60 px d'avant, qui
n'avaient pourtant aucun sélecteur — et 100 px les deux listes ouvertes.

Le texte des panneaux est à **12 px**, pas 10. À 10 px sur cet écran, le crochet
du « f », le point du « i » et le haut du « P » tenaient sur un seul pixel et se
lisaient comme tronqués — ils ne l'étaient pas, mesuré : l'encre flottait au
milieu de 16 px vides. C'était une question de définition, pas de découpe. Les
lignes suivent à 21 px, et **les panneaux passent de 240 à 280 px de large** :
agrandir le texte sans élargir la boîte aurait seulement déplacé le problème sur
la troncature des noms de périphériques (« Ryzen HD Aud… éo analogique »).

Le pourcentage a disparu des panneaux : la position de la jauge le dit déjà.
Il reste dans l'OSD, où il *est* l'information.

Les listes sont reconstruites à chaque ouverture — brancher un casque ajoute une
sortie, la débrancher la retire, et une liste mise en cache serait fausse au
moment précis où elle sert. Le périphérique courant se signale par un point
plutôt que par un aplat, pour rester lisible quelle que soit la palette, et les
noms sont tronqués **au milieu** : les descriptions PipeWire partagent souvent
le même début et ne se distinguent qu'à la fin (« Stéréo analogique » contre
« HDMI »).

Les surfaces n'ont pas de bordure : un liseré clair d'un pixel dessinait un
contour net qui jurait avec la pastille de la barre, qui n'en a pas. Elles se
détachent par leur fond et leur arrondi.

### Filtre lumière bleue (`hyprsunset`)

Dans le panneau luminosité, sous la jauge de l'écran : une seconde jauge, et
rien dans la barre. **Extrémité gauche = filtre coupé**, puis l'écran se
réchauffe vers la droite.

C'est une jauge et non un interrupteur parce que `hyprsunset` prend une
température, pas un booléen. Elle porte une *intensité* et non des kelvins :
afficher 6500 K à gauche et 2500 K à droite obligerait à savoir qu'une
température basse réchauffe — vrai en physique, contre-intuitif à l'usage. La
correspondance tient en une ligne : 0 % → `identity`, sinon 6500 K → 2500 K.

La jauge du bas plus le chevron occupent exactement la largeur de la jauge du
haut, et aucune largeur n'est calculée pour ça : c'est la boîte horizontale qui
le donne. Le chevron est poussé à droite dans sa boîte, parce qu'un glyphe ne
remplit pas la sienne et que c'est l'encre que l'œil compare. Ce qui dépasse
encore à l'image est la **poignée** de la jauge du haut, qui déborde de son rail
d'un rayon — un débordement propre à la position 100 %, pas un désalignement.

Le glyphe ☾ n'est pas cliquable : contrairement au son, il n'y a pas d'état
« coupé » à retrouver, la jauge à zéro *est* l'extinction.

Le chevron déplie la planification : un **interrupteur** « Planifié » dont le
libellé passe au blanc franc une fois armé — l'interrupteur montre la position,
la couleur confirme l'état — puis les heures de début et de fin, par pas de
30 min. Un interrupteur et non une ligne à
cliquer comme dans les listes de périphériques : là-bas le point marque un choix
parmi plusieurs, ici il n'y a rien à choisir, seulement quelque chose à armer —
et une ligne entière cliquable n'annonce pas qu'elle l'est. Les heures sont
retraitées sur le libellé de l'interrupteur : elles en dépendent, les décaler
moins que leur propre titre inverserait la hiérarchie.

Réglage à la souris seule, et ce n'est pas un oubli : le panneau se ferme dès
que la souris en sort, un champ de saisie y serait un piège.

**Deux pièges consignés.**

`hyprctl hyprsunset temperature` renvoie la **dernière température posée, même
après `identity`** : mesuré, il répond encore 3000 alors que l'écran est revenu
au neutre. Le démon ne sait donc pas dire « filtre coupé », et c'est pourquoi
l'état vit dans `~/.local/state/quick-panel/sunset.json` plutôt que d'être relu.

La plage traverse minuit (21:00 → 07:00) : le test est « début > fin ⇒ dedans si
`h >= début` **ou** `h < fin` ». La comparaison naïve `début <= h < fin` serait
fausse toute la nuit, précisément quand le filtre doit être allumé.

L'horaire est appliqué par le démon du panneau lui-même, toutes les minutes, et
**seulement aux bascules** : sans ça un réglage fait à la main serait écrasé
dans les soixante secondes. Un geste manuel vaut donc jusqu'à la prochaine
bascule horaire, sans désarmer la planification.

Sans le paquet, ou si le démon ne répond pas, la ligne devient inerte — glyphe
éteint, jauge sans poignée, chevron retiré — et le reste du panneau continue de
fonctionner : `common/` part aussi sur des machines qui n'ont pas `hyprsunset`.

### Bluetooth

Troisième panneau, même charpente que les autres : une ligne de tête dont le
glyphe commande l'alimentation et dont le chevron déplie la recherche, puis la
liste des appareils appairés. Clic sur un appareil pour le connecter ou le
déconnecter, clic sur un appareil trouvé pour l'appairer — `pair`, `trust` et
`connect` enchaînés, et `trust` n'est tenté que si l'appairage a réussi, sinon on
laisserait derrière un appareil « de confiance » jamais appairé.

Les appairés restent visibles en permanence, contrairement aux périphériques du
panneau son : ici c'est la liste qui est le sujet, pas l'accessoire d'une jauge.
Le connecté se signale par le même point que la sortie audio courante — les deux
listes disent la même chose et doivent se ressembler, d'où une fonction
`device_row()` partagée plutôt que deux constructions parallèles.

| Point | Choix |
|---|---|
| Largeur | 280px, comme le panneau son : deux surfaces de largeurs différentes sous la même pastille se remarquent |
| Barre | gris uniquement contrôleur éteint ou absent ; allumé sans appareil reste blanc, c'est le glyphe 󰂯 / 󰂱 qui dit le reste |
| Scan | `bluetoothctl --timeout 20` — il s'arrête seul, une découverte oubliée tient la radio éveillée |
| Appairage | pas de saisie de code : les appareils courants d'un laptop s'appairent sans, et `bluetoothctl` fournit son propre agent |

**Le piège : `bluetoothctl` n'échoue pas quand le service est arrêté, il
attend.** Indéfiniment. Il n'y a ni code d'erreur ni message — seul le délai
d'expiration finit par trancher, et c'est la sortie vide qui en résulte qui sert
de signal. D'où trois états et non deux : allumé, éteint, et *pas de réponse*.
Sans cette distinction, un service arrêté afficherait « aucun appareil » pour un
bluetooth qui ne tourne même pas.

Ce délai est ramené à **0,8 s** pour les seuls appels bluetooth, contre 2 s
ailleurs. Ce n'est pas une marge de lenteur : `bluetoothctl` répond en quelques
millisecondes quand le service tourne, jamais quand il est arrêté. C'est donc un
plafond de blocage, et le panneau est présenté **avant** d'être relu — faire
attendre une surface derrière un sous-processus est ce qui rendait l'ouverture
perceptiblement lente avant qu'on ne passe les panneaux en démons.

`bluetoothd` s'active par D-Bus : le démon lit l'état du contrôleur dès sa
construction, au démarrage de session, ce qui le réveille et évite que le
premier clic paie ce démarrage.

**Les appareils anonymes sont écartés de la recherche.** Un scan ramène surtout
des balises BLE et des téléphones en adresse aléatoire, sans nom à afficher :
`bluetoothctl` rend alors l'adresse elle-même, tirets à la place des
deux-points. Mesuré ici, six appareils trouvés dont cinq de cette espèce — six
lignes d'hexadécimal pour un seul appareil reconnaissable. On ne choisit pas
sciemment d'appairer ce qu'on ne peut pas nommer. Au-delà de cinq lignes, la
liste défile au lieu d'étirer le panneau.

`connect` et `pair` négocient avec un appareil distant et prennent plusieurs
secondes. Ils passent donc par `run_async()` (`Gio.Subprocess`) et non par
`run()` : autrement le panneau resterait figé pendant toute l'opération, sans
animation ni survol. La ligne visée devient insensible en attendant — sans quoi
rien n'indiquerait qu'il se passe quelque chose, et on recliquerait.

Le service doit être activé une fois, à la main :

```bash
sudo systemctl enable --now bluetooth.service
```

### Retour visuel des touches (OSD)

Les touches volume, micro et luminosité affichent le niveau atteint en bas de
l'écran, puis s'effacent après 1,5 s — délai ré-armé à chaque appui, de sorte
qu'une rafale prolonge l'affichage au lieu de le faire clignoter.

Deux morceaux : **`osd.sh`** applique le changement et réveille le démon,
**`quick-panel.py osd`** affiche. Le contrôle à montrer transite par
`$XDG_RUNTIME_DIR/quick-panel-osd.req` plutôt que par un second signal —
`SIGUSR2` suffirait pour deux contrôles, pas pour les suivants.

| Point | Choix |
|---|---|
| Position | ancré en bas : la pastille occupe déjà le centre haut |
| Clavier | `KeyboardMode.NONE` — régler le son n'interrompt jamais une saisie |
| Jauge | non interactive, sans poignée : elle rend compte, elle ne se règle pas |
| Animation | glissement de 180 ms, décélération cubique (`QUICK_PANEL_ANIM_MS`) |

**Pourquoi le client est en shell.** Il était d'abord en Python : 70 ms par
appel, dont 19 rien que pour démarrer l'interpréteur, contre **40 ms
d'intervalle de répétition clavier**. Maintenir la touche enfoncée empilait donc
des processus plus vite qu'ils ne se terminaient ; le CPU saturait, le démon
n'avait plus sa boucle principale, et la jauge restait figée pendant tout
l'appui avant de sauter d'un coup au relâchement. En shell l'appel coûte ~22 ms,
et la jauge suit la rafale.

L'animation utilise une minuterie ordinaire, pas `add_tick_callback` : l'horloge
de trame d'un widget ne tourne pas tant que sa surface est masquée, et l'OSD
l'est entre deux appuis — l'animation serait restée figée en chemin.

### Verrouillage et mise en veille

Échelle sans chevauchement : luminosité réduite à **2 min 30**, verrouillage à
**5 min**, écran éteint à **5 min 30**, suspension à **30 min**. `grace = 0` sur
hyprlock : le mot de passe est exigé immédiatement.

### Énergie — extinction propre (`battery-guard.sh`)

Sous **3 %** sur batterie, une notification critique annonce l'extinction, puis
la machine s'éteint **60 secondes plus tard**. Rebrancher le secteur pendant ce
délai annule tout : la notification critique est alors *remplacée* par un accusé
discret plutôt que doublée. Le script sonde toutes les 60 s, et toutes les 15 s
sous 10 % — à 3 % près, une fenêtre aveugle d'une minute est trop large.

**Pourquoi éteindre et non mettre en veille.** L'hibernation est impossible
ici : aucun swap (`swapon` ne renvoie rien) et pas de `resume=` dans
`/proc/cmdline`, donc nulle part où écrire la RAM. Et la seule veille disponible
est `s2idle` (`/sys/power/mem_sleep`), qui continue de consommer : s'endormir à
3 % viderait le reste et perdrait tout au réveil. L'extinction ferme les
applications proprement — c'est le seul geste sûr sur cette machine.

Pas de palier d'avertissement à 20 % ou 10 % : la LED du bouton d'alimentation
clignote déjà sous 20 %, le matériel fait ce travail.

**Piège à ne pas reproduire :** la batterie s'appelle **`BAT1`** sur ce laptop,
pas `BAT0`. Le script résout le chemin par glob et **sort en silence** s'il n'y
a aucune batterie — `common/` est partagé avec le homelab, où des machines fixes
chargent le même fichier.

### Profils d'énergie (`power-profiles-daemon`)

Un clic sur la **pastille batterie** ouvre la liste des profils — Économie,
Équilibré, Performance — un par ligne, avec un point sur celui qui est actif.
Choisir en applique un autre.

**Pas de module dans la barre**, alors que waybar en fournit un nativement : ce
serait une icône de plus pour une information déjà portée par l'icône batterie,
et le clic sur celle-ci ne servait à rien jusqu'ici. Le panneau réutilise
exactement la liste du sélecteur audio et du bluetooth — le point y dit déjà
« c'est celui-ci, parmi plusieurs ». Aucune CSS nouvelle.

Pas de ligne de tête ni de glyphe non plus, contrairement au panneau bluetooth :
il n'y a rien à allumer ici, un profil est toujours en vigueur et on ne fait
qu'en changer. Le panneau est donc exactement ce qu'il montre. Il garde en
revanche les 280 px des autres : quatre surfaces pendent de la même pastille,
une plus étroite se remarquerait en passant de l'une à l'autre.

L'ordre est **du plus sobre au plus gourmand**, alors que `powerprofilesctl
list` les rend dans l'ordre inverse : une liste de réglages se lit comme une
jauge, minimum à gauche — ici en haut.

Vérifié : passer sur Économie fait suivre les deux étages du matériel,
`/sys/firmware/acpi/platform_profile` → `low-power` et l'`energy_performance_
preference` de `amd-pstate` → `power`.

**Dégradation.** Paquet absent, la ligne dit « power-profiles-daemon absent » ;
binaire présent mais service muet, « service d'énergie arrêté ». Le panneau reste
ouvrable dans les deux cas — `common/` est partagé avec des machines qui n'ont
pas forcément le paquet.

**Piège à ne pas reproduire :** `run()` termine par un `.strip()` global, qui
rogne l'indentation de la **première ligne seulement**. Un motif qui reconnaissait
les profils à leurs deux espaces de tête les trouvait donc tous sauf celui du
haut — `performance` manquait au panneau, sans aucun message. Le motif s'applique
maintenant à la ligne déjà débarrassée de son indentation.

### Trousseau (`gnome-keyring`)

`org.freedesktop.secrets` — le nom sous lequel les applications rangent jetons
et mots de passe — n'avait **aucun propriétaire ni activation D-Bus** :

```
$ busctl --user call … GetNameOwner s org.freedesktop.secrets
Call failed: The name does not have an owner
```

VSCodium passe par `libsecret` : faute de coffre, ses jetons finissaient en
clair dans son propre dossier. `gnome-keyring` fournit le service et PAM
l'ouvre avec la session, sans mot de passe supplémentaire. Les deux lignes vont
dans `/etc/pam.d/greetd` — **après** l'`include` qui collecte le mot de passe,
sinon le module n'a rien à intercepter :

```
auth       optional     pam_gnome_keyring.so
session    optional     pam_gnome_keyring.so auto_start
```

`greetd` et non `system-login` : seule la connexion graphique est touchée, les
TTY gardent une chaîne PAM intacte — c'est la porte de sortie en cas de
problème. Et `optional` garantit qu'un échec du module ne peut jamais bloquer
l'authentification.

**Validé** : `secret-tool store` puis `lookup` passent en `rc=0` sans qu'aucun
dialogue n'apparaisse, et la collection `Login` se déclare déverrouillée. C'est
le seul test qui prouve quelque chose ici — l'absence de message d'erreur n'en
est pas un, un trousseau manquant étant silencieux par nature : les applications
se rabattent sur un stockage en clair sans se plaindre.

**Le piège de la mi-session.** Un trousseau créé pendant que le démon tourne
déjà laisse un état D-Bus bancal : le service annonce la collection mais l'objet
n'existe pas, et toute écriture attend indéfiniment un prompteur qui ne s'affiche
jamais.

```
No such secret collection at path: /org/freedesktop/secrets/collection/login
```

**Une reconnexion suffit à réparer** — les fichiers ne sont pas corrompus, il ne
faut surtout pas les supprimer par réflexe. Corollaire : ne jamais créer le
trousseau à la main depuis le prompteur `gcr`. Son mot de passe doit être celui
de la session, ce que seul `pam_gnome_keyring.so` sait faire ; un coffre créé
autrement ne se déverrouillera plus jamais tout seul.

**Mise au point sur `kwallet.portal`**, pour ne pas repartir le chercher : ce
portail n'est *pas* « déclaré sans rien derrière ». Le paquet `kwallet` est
installé et fournit `ksecretd`, qui revendique bien `org.freedesktop.secrets`.
Mais le fichier porte `UseIn=kde` et `hyprland-portals.conf` impose
`default=hyprland;gtk` : il n'est **jamais sélectionné** dans cette session.
`ksecretd` a été écarté parce qu'il n'est activable que sous
`org.kde.secretservicecompat` — il ne démarrerait donc jamais seul sous le nom
que les applications interrogent — et qu'il ferait surgir un dialogue Qt/KDE
dans une session entièrement GTK.

### Presse-papiers

`cliphist` alimenté en continu par deux watchers `wl-paste` (texte et image),
consultable via rofi avec `SUPER+SHIFT+V`.

## Raccourcis clavier

`SUPER` est la touche de modification. Clavier **AZERTY** : les workspaces se
prennent sans SHIFT (`SUPER+&`, `SUPER+é`, …).

### Applications

| Touches | Action |
|---|---|
| `SUPER+Return` | terminal tuilé |
| `SUPER+Q` | terminal flottant |
| `SUPER+R` | lanceur d'applications |
| `SUPER+E` | gestionnaire de fichiers |
| `SUPER+F` / `SUPER+I` | Firefox / VSCodium |
| `SUPER+W` | sélecteur de wallpaper |
| `SUPER+SHIFT+V` | historique du presse-papiers |
| `SUPER+L` | verrouiller |
| `SUPER+SHIFT+E` | menu extinction (avec confirmation) |
| `SUPER+B` | masquer/afficher la barre |

### Fenêtres

| Touches | Action |
|---|---|
| `SUPER+C` | fermer |
| `SUPER+SHIFT+F` / `SUPER+CTRL+F` | plein écran total / dans les gaps |
| `SUPER+V` | basculer flottant |
| `SUPER+J` | inverser le sens de découpe |
| `SUPER+flèches` | déplacer le focus |
| `SUPER+SHIFT+flèches` | déplacer la fenêtre |
| `SUPER+CTRL+flèches` | redimensionner |
| `SUPER+clic gauche / droit` | déplacer / redimensionner à la souris |
| `ALT+Tab` / `ALT+SHIFT+Tab` | fenêtre suivante / précédente du workspace |
| `SUPER+S` / `SUPER+CTRL+S` | afficher le scratchpad / y envoyer la fenêtre |
| `SUPER+SHIFT+R` | recharger Hyprland |
| `SUPER+SHIFT+M` | quitter Hyprland |

L'alt-tab est volontairement **sans `bringactivetotop`**, contrairement à la
recette qui circule pour Hyprland. Mesuré ici : ce dispatcher remonte la fenêtre
flottante dans la liste interne, donc il change l'ordre que `cyclenext` parcourt
— une pression sur deux ne faisait plus rien. Et il ne sert à rien, Hyprland 0.56
faisant déjà passer une flottante devant au seul focus. Deux binds au lieu de
quatre, et un cycle régulier dans les deux sens.

`SUPER+SHIFT+M` et non `SUPER+M` : l'ancien raccourci était collé à `SUPER+L`
(verrouiller) et fermait la session sans confirmation.

### Captures

| Touches | Action |
|---|---|
| `SUPER+SHIFT+S` | fenêtre |
| `SUPER+SHIFT+ALT+S` | région |
| `SUPER+CTRL+ALT+S` | écran entier |

Les touches volume, micro, luminosité et lecture fonctionnent y compris écran
verrouillé, et affichent un OSD en bas de l'écran.

## Sécurité

`hypr/security/permissions.conf` est réellement actif (`enforce_permissions = 1`) :
seuls `grim`, le portail xdg-desktop et `hyprpicker` peuvent capturer l'écran,
seul `hyprpm` peut charger des plugins. **Une modification de ce fichier exige un
redémarrage complet de Hyprland, un `hyprctl reload` ne suffit pas.**

`.claude/settings.json` interdit à Claude Code `pacman -S/-R`, `yay -S/-R`,
`systemctl`, `sudo` et `rm -rf`.

## Nommage des machines (univers Dune)

- `arrakis-core` — laptop principal, machine pilote
- PC fixe / homelab — à nommer

## Vérifier une modification visuelle

Rien n'est déclaré fait sans capture : plusieurs défauts de ce repo (icônes
vides, désalignement, panneaux trop hauts) n'étaient visibles qu'à l'image. Trois
pièges ont chacun coûté une conclusion fausse, autant les écrire.

**`grim -g` prend des coordonnées logiques et rend l'image en pixels
physiques.** Les deux à la fois, et c'est ce qui trompe : un layer signalé par
`hyprctl` en `500 46 280 75` se recadre avec ces valeurs telles quelles, mais
l'image obtenue fait 1,5 fois plus — `-g "500,46 280x75"` sur cet écran en
`scale 1.5` donne un PNG de 420×112. Multiplier les coordonnées par 1,5 « pour
compenser » recadre à côté, sur le fond d'écran, et fait conclure que la surface
n'est pas là. Vérifier au besoin que la taille du PNG vaut bien 1,5 fois la
géométrie demandée : c'est la preuve qu'on a visé juste.

Corollaire pratique : le panneau se referme seul 2,5 s après ouverture s'il n'est
jamais survolé, ce qui laisse peu de marge pour capturer. `hyprctl dispatch
movecursor <x> <y>` en coordonnées logiques, au centre de la surface, le maintient
ouvert aussi longtemps qu'il faut.

**Mesurer un alignement par rapport au fond du panneau, jamais par un seuil de
luminosité absolu.** Le chevron est à 40 % d'opacité et passe sous le seuil : le
détecteur accroche alors le bord arrondi de la surface et renvoie la même valeur
pour toutes les lignes — un « 0 px d'écart » qui ne veut rien dire.

**Un glyphe qui paraît tronqué ne l'est presque jamais.** Avant de toucher à la
mise en page, relever l'étendue verticale de l'encre : si elle flotte au milieu
de plusieurs pixels vides, c'est la définition qui manque, pas la hauteur. Les
métriques de la police tranchent — c'est ainsi qu'a été trouvé le vrai défaut de
`CommitMono`, qui déclare une descendante plus courte que ses propres jambages.

Enfin, `pgrep -f` et `pkill -f` **matchent leur propre ligne de commande** quand
on les lance depuis un shell non interactif : toujours filtrer, sinon on se
compte comme vivant, ou on se tue soi-même.

## Reste à faire

- Écran de connexion `regreet`, aux couleurs du wallpaper, à la place de
  `tuigreet`. Seule pièce qui écrirait hors de `$HOME`.
- Gestion des écrans externes : profils de disposition et raccourci de bascule.
  **Volontairement repoussé** — un seul écran est branché sur `arrakis-core`, on
  livrerait du code dont aucun résultat n'est vérifiable.
- Duplication sur le reste de la flotte une fois `arrakis-core` figée.
